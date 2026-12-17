from __future__ import annotations

import shutil
import logging
import math
import queue
import subprocess
import threading
import time
from pathlib import Path

from .models import Scene
from .native_visuals import caption_cards, read_srt, scene_cards
from .stickman import SceneAnimation, plan_scene_animations


logger = logging.getLogger("mysterymind.render")

SCENE_TRANSITION_SECONDS = 0.65
STICKMAN_ACTION_FRAME_COUNT = 90


def _stickman_sprite_sequences(scenes: list[Scene], work_dir: Path) -> tuple[list[Path], list[SceneAnimation]]:
    """Render one finite, scene-specific action sequence per distinct pose."""
    plans = plan_scene_animations(scenes)
    root = work_dir / "visuals" / "stickman-guide-v4"
    swift = shutil.which("swift")
    script = Path(__file__).with_name("render_stickman_overlay.swift")
    if not swift or not script.is_file():
        raise RuntimeError("Swift/AppKit and the bundled stickman renderer are required when VIDEO_RENDER_STYLE enables stickman visuals")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    module_cache = root / "swift-module-cache"
    result_paths: list[Path] = []
    rendered: dict[tuple[str, str, int], Path] = {}
    for plan in plans:
        key = (plan.action, plan.prop, plan.variant)
        directory = rendered.get(key)
        if directory is None:
            directory = root / f"{plan.action}-{plan.prop}-v{plan.variant}"
            expected = [directory / f"frame_{index:03}.png" for index in range(STICKMAN_ACTION_FRAME_COUNT)]
            if not all(path.is_file() and path.stat().st_size > 100 for path in expected):
                directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                result = subprocess.run(
                    [swift, "-module-cache-path", str(module_cache), str(script),
                     str(directory), plan.action, plan.prop, str(plan.variant)],
                    capture_output=True, text=True, timeout=300, check=False,
                )
                if result.returncode:
                    raise RuntimeError(f"Could not render the {plan.action} stickman action: {(result.stderr or result.stdout)[-1800:]}")
                missing = [path.name for path in expected if not path.is_file()]
                if missing:
                    raise RuntimeError(f"Stickman {plan.action} action is missing {len(missing)} animation frame(s)")
            rendered[key] = directory
        result_paths.append(directory)
    return result_paths, plans


class FFmpegRenderer:
    def __init__(self, ffmpeg: str = "ffmpeg", *, stickman_enabled: bool = False, editorial_enabled: bool = False, overlay_scene_cards: bool = True):
        self.ffmpeg = shutil.which(ffmpeg) or ffmpeg
        self.stickman_enabled = stickman_enabled
        self.editorial_enabled = editorial_enabled
        self.overlay_scene_cards = overlay_scene_cards

    def render(self, scenes: list[Scene], audio_path: Path, subtitle_path: Path, output: Path, work_dir: Path, category: str, *, job_id: str | None = None) -> None:
        if not scenes or not audio_path.is_file() or not subtitle_path.is_file():
            raise RuntimeError("Renderer requires scenes, narration audio, and subtitles")
        cues = read_srt(subtitle_path)
        if not cues:
            raise RuntimeError("Renderer requires at least one valid subtitle cue")
        output.parent.mkdir(parents=True, exist_ok=True)
        visual_dir = work_dir / "visuals"
        visual_dir.mkdir(parents=True, exist_ok=True)
        style = "editorial" if self.editorial_enabled else "legacy"
        scene_pngs = scene_cards(scenes, category, visual_dir, style=style)
        caption_pngs = caption_cards(cues, visual_dir, style=style)

        stickman_sequences: list[Path] = []
        animation_plans: list[SceneAnimation] = []
        if self.stickman_enabled:
            stickman_sequences, animation_plans = _stickman_sprite_sequences(scenes, work_dir)

        command = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
        graph: list[str] = []
        scene_labels: list[str] = []
        scene_durations: list[float] = []
        next_input = 0
        overlay_indices: dict[int, int] = {}
        # A single generated image for a 50-second narration beat looks like
        # a frozen slideshow.  Pollinations writes sibling files with
        # ``_v02``/``_v03`` suffixes; flatten those into short timeline
        # segments (normally ~6–8 seconds each) before building the graph.
        render_segments: list[tuple[int, Scene, Path | None, float]] = []
        pollinations_pool = sorted(
            candidate for candidate in (work_dir / "assets").glob("pollinations_scene_*")
            if candidate.is_file() and candidate.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
        )
        for scene_index, scene in enumerate(scenes):
            duration = max(0.5, scene.end - scene.start)
            asset = Path(scene.asset_path) if scene.asset_path and Path(scene.asset_path).is_file() else None
            variants: list[Path | None] = [asset]
            if asset and asset.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                variants.extend(sorted(
                    candidate for candidate in asset.parent.glob(f"{asset.stem}_v*")
                    if candidate.is_file() and candidate.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
                ))
                if asset.name.startswith("pollinations_scene_"):
                    # Never let a single generated still cover a long beat.
                    # If the provider was rate-limited for some variants, use
                    # the other topic-matched generated plates as temporary
                    # coverage; the next run will fill the full set.
                    desired = max(len(variants), math.ceil(duration / 8.0))
                    for candidate in pollinations_pool:
                        if candidate not in variants:
                            variants.append(candidate)
                        if len(variants) >= desired:
                            break
                    if len(variants) < desired:
                        variants.extend(variants[: desired - len(variants)])
            # Non-generated providers and fallback cards remain one segment.
            if not asset:
                variants = [None]
            segment_duration = duration / len(variants)
            for variant_asset in variants:
                render_segments.append((scene_index, scene, variant_asset, segment_duration))

        for segment_index, (scene_index, scene, asset, duration) in enumerate(render_segments):
            scene_durations.append(duration)
            # Give every clip enough tail for a clean dissolve at its boundary.
            clip_duration = duration + SCENE_TRANSITION_SECONDS
            if asset:
                if asset.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                    command += ["-loop", "1", "-framerate", "30", "-i", str(asset)]
                else:
                    command += ["-stream_loop", "-1", "-i", str(asset)]
            else:
                command += ["-loop", "1", "-framerate", "30", "-i", str(scene_pngs[scene_index])]
            source_input = next_input
            next_input += 1
            if asset:
                # Add gentle movement to photographic footage only. Panning a
                # full-frame infographic slides its carefully placed labels off
                # the canvas and makes the card look clipped.
                frame_count = max(1, round(clip_duration * 30))
                pan_x = f"(iw-iw/zoom)*on/{frame_count}"
                pan_y = f"(ih-ih/zoom)*(1-on/{frame_count})" if segment_index % 2 == 0 else f"(ih-ih/zoom)*on/{frame_count}"
                visual_filter = (
                    f"scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fps=30,"
                    f"zoompan=z='min(1+0.06*on/{frame_count},1.06)':x='{pan_x}':y='{pan_y}':d=1:s=1920x1080:fps=30"
                )
            else:
                visual_filter = "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30"
                if self.overlay_scene_cards and self.editorial_enabled:
                    # Add a restrained camera push to original illustrations so
                    # fallback visuals keep moving without turning into a loop.
                    frame_count = max(1, round(clip_duration * 30))
                    visual_filter += (
                        f",zoompan=z='min(1+0.025*on/{frame_count},1.025)':"
                        f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s=1920x1080:fps=30"
                    )
            graph.append(
                f"[{source_input}:v]{visual_filter},trim=duration={clip_duration:.4f},"
                f"setpts=PTS-STARTPTS,format=yuv420p[base{segment_index}]"
            )
            if asset:
                # Scene-card inputs are optional.  When disabled, keep the
                # input graph aligned with the actual ffmpeg inputs; adding a
                # phantom index here shifts captions/audio and can reintroduce
                # the old white editorial card by accident.
                overlay_input = None
                if self.overlay_scene_cards:
                    overlay_input = next_input
                    next_input += 1
                    overlay_indices[segment_index] = overlay_input
                if self.overlay_scene_cards and self.editorial_enabled:
                    title_duration = min(4.2, clip_duration)
                    fade_out_start = max(0.0, title_duration - 0.42)
                    command += ["-loop", "1", "-framerate", "30", "-t", f"{title_duration:.4f}", "-i", str(scene_pngs[scene_index])]
                    title_label = f"editorialtitle{segment_index}"
                    graph.append(
                        f"[{overlay_input}:v]format=rgba,fade=t=in:st=0:d=0.32:alpha=1,"
                        f"fade=t=out:st={fade_out_start:.4f}:d=0.42:alpha=1[{title_label}]"
                    )
                    graph.append(
                        f"[base{segment_index}][{title_label}]overlay=x=0:y=0:format=auto:"
                        f"eof_action=pass:shortest=0:enable='between(t\\,0\\,{title_duration:.4f})'[scene{segment_index}]"
                    )
                elif self.overlay_scene_cards and overlay_input is not None:
                    command += ["-i", str(scene_pngs[scene_index])]
                    graph.append(
                        f"[base{segment_index}][{overlay_input}:v]overlay=x=0:y=0:format=auto:"
                        f"eof_action=repeat:shortest=0[scene{segment_index}]"
                    )
                scene_labels.append(f"[scene{segment_index}]" if self.overlay_scene_cards else f"[base{segment_index}]")
            else:
                scene_labels.append(f"[base{segment_index}]")

        previous = scene_labels[0][1:-1]
        elapsed = scene_durations[0]
        for index in range(1, len(scene_labels)):
            next_label = f"xfade{index}"
            graph.append(
                f"[{previous}]{scene_labels[index]}xfade=transition=fade:"
                f"duration={SCENE_TRANSITION_SECONDS:.4f}:offset={elapsed:.4f}[{next_label}]"
            )
            previous = next_label
            elapsed += scene_durations[index]
        graph.append(f"[{previous}]null[base]")
        caption_input_indices: list[int] = []
        for path in caption_pngs:
            command += ["-i", str(path)]
            caption_input_indices.append(next_input)
            next_input += 1

        previous = "base"
        if self.stickman_enabled:
            scene_offset = 0.0
            for index, (scene, sprite_dir, animation) in enumerate(zip(scenes, stickman_sequences, animation_plans)):
                start = scene_offset
                end = scene_offset + scene_durations[index]
                sprite_input = next_input
                command += [
                    "-itsoffset", f"{start:.4f}", "-framerate", "30", "-start_number", "0",
                    "-i", str(sprite_dir / "frame_%03d.png"),
                ]
                next_input += 1
                sprite_label = f"stickmanframes{index}"
                overlay_label = f"stickman{index}"
                graph.append(f"[{sprite_input}:v]fps=30,scale=310:535:force_original_aspect_ratio=decrease,format=rgba[{sprite_label}]")
                enable = f"between(t\\,{start:.4f}\\,{end:.4f})"
                graph.append(
                    f"[{previous}][{sprite_label}]overlay=x=W-w-28:y=H-h-240:format=auto:"
                    f"eof_action=repeat:shortest=0:enable='{enable}'[{overlay_label}]"
                )
                previous = overlay_label
                scene_offset = end
            logger.info(
                "scene-specific stickman actions enabled",
                extra={"stage": "render", "event": "stickman_scene_actions_enabled", "scene_count": len(animation_plans),
                       "actions": [animation.action for animation in animation_plans]},
            )
        if self.editorial_enabled:
            logger.info("editorial scene titles enabled", extra={"stage": "render", "event": "editorial_titles_enabled", "scene_count": len(scenes)})
        for index, (cue, input_index) in enumerate(zip(cues, caption_input_indices)):
            next_label = f"caption{index}"
            start, end = max(0.0, cue.start), max(0.0, cue.end)
            enable = f"between(t\\,{start:.4f}\\,{end:.4f})"
            graph.append(
                f"[{previous}][{input_index}:v]overlay=x=(W-w)/2:y=H-h-64:format=auto:"
                f"eof_action=repeat:shortest=0:enable='{enable}'[{next_label}]"
            )
            previous = next_label

        graph.append(f"[{previous}]format=yuv420p[vout]")
        audio_input = next_input
        command += ["-i", str(audio_path)]
        graph.append(f"[{audio_input}:a]loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
        command += [
            "-filter_complex", ";".join(graph), "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-r", "30", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest",
            "-progress", "pipe:1", "-stats_period", "5", str(output),
        ]
        started = time.monotonic()
        expected_duration = max((scene.end for scene in scenes), default=0.0)
        logger.info("FFmpeg encoding started", extra={"job_id": job_id, "stage": "render", "event": "ffmpeg_encode_started", "scene_count": len(scenes)})
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        output_lines: queue.Queue[str | None] = queue.Queue()

        def read_progress() -> None:
            assert process.stdout is not None
            try:
                for output_line in process.stdout:
                    output_lines.put(output_line.rstrip())
            finally:
                process.stdout.close()
                output_lines.put(None)

        reader = threading.Thread(target=read_progress, name="ffmpeg-progress-reader", daemon=True)
        reader.start()
        last_logged = started
        current_seconds = 0.0
        current_frame = 0
        recent_output: list[str] = []
        reader_done = False
        while process.poll() is None or not reader_done:
            if time.monotonic() - started > 7200:
                process.kill()
                process.wait()
                raise RuntimeError("FFmpeg render exceeded the two-hour limit")
            try:
                progress_line = output_lines.get(timeout=1)
            except queue.Empty:
                continue
            if progress_line is None:
                reader_done = True
                continue
            if "=" not in progress_line:
                if progress_line.strip():
                    recent_output.append(progress_line)
                    recent_output = recent_output[-20:]
                continue
            key, value = progress_line.split("=", 1)
            try:
                if key == "out_time_us":
                    current_seconds = max(current_seconds, int(value) / 1_000_000)
                elif key == "out_time_ms":
                    current_seconds = max(current_seconds, int(value) / 1_000_000)
                elif key == "frame":
                    current_frame = int(value)
            except ValueError:
                continue
            if key == "progress" and value == "continue" and time.monotonic() - last_logged >= 15:
                percent = min(99, round(current_seconds * 100 / expected_duration)) if expected_duration > 0 else None
                logger.info(
                    "FFmpeg render progress",
                    extra={"job_id": job_id, "stage": "render", "event": "ffmpeg_render_progress", "elapsed_seconds": round(time.monotonic() - started, 1), "progress_seconds": round(current_seconds, 1), "progress_percent": percent, "frame": current_frame},
                )
                last_logged = time.monotonic()
        return_code = process.wait()
        reader.join(timeout=2)
        if return_code or not output.is_file():
            detail = "\n".join(recent_output)[-3000:]
            raise RuntimeError(f"FFmpeg render failed (exit {return_code}): {detail}")
        output.chmod(0o600)
        logger.info("FFmpeg encoding completed", extra={"job_id": job_id, "stage": "render", "event": "ffmpeg_encode_completed", "elapsed_seconds": round(time.monotonic() - started, 1), "progress_seconds": round(current_seconds, 1), "frame": current_frame, "bytes": output.stat().st_size})
