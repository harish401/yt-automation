from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import cairosvg

from .editorial_storyboard import storyboard_for_narration
from .native_visuals import read_srt
from .svg_assets import build_svg_frame


class SVGDocumentaryRenderer:
    """SVG-first renderer for full documentary videos.

    SVG is the scene source of truth; CairoSVG rasterizes animated frames and
    FFmpeg performs the final video/audio mux.  The renderer intentionally uses
    a modest frame sampling rate while generating frames, then encodes at 30fps
    so long daily jobs remain practical on a laptop.
    """

    def __init__(self, ffmpeg: str = "ffmpeg", render_fps: int = 15):
        self.ffmpeg = shutil.which(ffmpeg) or ffmpeg
        self.render_fps = render_fps

    def render(self, scenes, audio_path: Path, subtitle_path: Path, output: Path, work_dir: Path, category: str, *, job_id: str | None = None) -> None:
        if not scenes or not audio_path.is_file() or not subtitle_path.is_file():
            raise RuntimeError("SVG documentary renderer requires scenes, narration audio, and subtitles")
        captions = read_srt(subtitle_path)
        beats = storyboard_for_narration(scenes, captions)
        duration = max(scene.end for scene in scenes)
        root = work_dir / "svg-documentary"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        timeline = {
            "engine": "svg_documentary",
            "duration": duration,
            "render_fps": self.render_fps,
            "beats": [
                {"scene_id": index + 1, "start": beat.start, "end": beat.end, "title": beat.title,
                 "kind": beat.kind, "values": list(beat.values), "voice_text": beat.voice_text}
                for index, beat in enumerate(beats)
            ],
            "captions": [{"start": cue.start, "end": cue.end, "text": cue.text} for cue in captions],
        }
        timeline_path = root / "timeline.json"
        timeline_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
        timeline_path.chmod(0o600)
        frame_dir = Path(tempfile.mkdtemp(prefix="mysterymind-svg-", dir="/private/tmp"))
        try:
            total = int(duration * self.render_fps)
            for index in range(total):
                clock = index / self.render_fps
                beat = next((item for item in beats if item.start <= clock < item.end), beats[-1])
                progress = max(0.0, min(1.0, (clock - beat.start) / max(0.05, beat.end - beat.start)))
                caption = next((cue.text for cue in captions if cue.start <= clock < cue.end), "")
                svg = build_svg_frame(kind=beat.kind, title=beat.title, voice_text=beat.voice_text,
                                      caption=caption, category=category, progress=progress, clock=clock)
                cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(frame_dir / f"frame_{index:06d}.png"), output_width=1920, output_height=1080)
            silent = root / "visuals-only.mp4"
            result = subprocess.run([
                self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(self.render_fps),
                "-i", str(frame_dir / "frame_%06d.png"), "-vf", "fps=30", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(silent),
            ], capture_output=True, text=True, timeout=3600, check=False)
            if result.returncode:
                raise RuntimeError(f"SVG frame encoding failed: {result.stderr[-2000:]}")
            output.parent.mkdir(parents=True, exist_ok=True)
            mux = subprocess.run([
                self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(silent), "-i", str(audio_path),
                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-shortest", "-movflags", "+faststart", str(output),
            ], capture_output=True, text=True, timeout=1800, check=False)
            if mux.returncode:
                raise RuntimeError(f"SVG audio mux failed: {mux.stderr[-2000:]}")
        finally:
            shutil.rmtree(frame_dir, ignore_errors=True)
