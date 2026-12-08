from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from .models import Episode, Scene
from .subtitles import build_srt
from .tts import PiperTTS, probe_duration


SHORT_MIN_SECONDS = 30.0
SHORT_MAX_SECONDS = 60.0


@dataclass(frozen=True)
class SceneAnimation:
    """A deterministic pose/action and visual prop for one narration scene."""

    action: str
    prop: str
    variant: int = 0


def topic_prop_for_text(text: str) -> str:
    """Choose a restrained prop family from the actual narration and scene text."""
    value = text.lower()
    if re.search(r"\b(stock|invest(?:ing|or|ors)?|finance|financial|cash|business|berkshire|buffett|insurance|earnings|capital|profit|revenue|market)\b", value):
        return "finance"
    if re.search(r"\b(chip|semiconductor|computer|technology|software|artificial intelligence|\bai\b|data center|robot)\b", value):
        return "technology"
    if re.search(r"\b(arctic|antarctic|country|countries|border|geography|geographic|trade route|world map|region|territory|ocean|continent)\b", value):
        return "geography"
    if re.search(r"\b(health|medical|medicine|hospital|disease|doctor|heart rate)\b", value):
        return "health"
    if re.search(r"\b(science|physics|atom|molecule|experiment|research|space|satellite|planet|orbit)\b", value):
        return "science"
    return "general"


def classify_scene_action(scene: Scene, index: int, total: int) -> str:
    """Map a planned scene to one of six actions using its heading and narration."""
    heading = scene.heading.lower()
    value = " ".join((scene.narration, scene.visual_prompt, scene.search_terms)).lower()
    if re.search(r"\b(conclusion|takeaway|key lesson|final thought)\b", heading):
        return "conclusion"
    if re.search(r"\b(mystery|unknown|uncertain|uncertainty|unanswered)\b", heading):
        return "mystery"
    if re.search(r"\b(evidence|facts?|data|studies|statistics)\b", heading):
        return "evidence"
    if re.search(r"\b(how it works|mechanism|process|flow|cycle|steps)\b", heading):
        return "mechanism"
    if re.search(r"\b(hook|question)\b", heading) or index == 0:
        return "hook"

    if re.search(r"\b(mystery|unknown|uncertain|uncertainty|unanswered|not yet known|investigate|question remains)\b", value):
        return "mystery"
    if re.search(r"\b(evidence|fact|facts|data|study|studies|research|record|records|percent|outperform|compared|comparison|statistics)\b|\b\d+(?:\.\d+)?%", value):
        return "evidence"
    if re.search(r"\b(how it works|how .* works|mechanism|process|flow|cycle|steps|drives|leads to|works by|operates)\b", value):
        return "mechanism"
    if re.search(r"\b(imagine|what if|why does|why did|could it be|the puzzle|the question)\b|\?", value):
        return "hook"
    if total > 1 and index == total - 1:
        return "conclusion"
    return "explanation"


def plan_scene_animations(scenes: list[Scene]) -> list[SceneAnimation]:
    """Return stable, scene-specific animation selections in narrative order."""
    total = len(scenes)
    return [
        SceneAnimation(
            action=classify_scene_action(scene, index, total),
            prop=topic_prop_for_text(" ".join((scene.heading, scene.narration, scene.visual_prompt))),
            variant=index % 2,
        )
        for index, scene in enumerate(scenes)
    ]


def _story_chunks(text: str) -> list[str]:
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part.strip()]
    if len(sentences) >= 3:
        return [sentences[0], " ".join(sentences[1:-1]), sentences[-1]]
    words = text.split()
    if len(words) < 3:
        return [text.strip(), text.strip(), text.strip()]
    size = math.ceil(len(words) / 3)
    return [" ".join(words[start : min(len(words), start + size)]) for start in range(0, len(words), size)][:3]


def build_short_animation_phases(title: str, narration: str, duration: float) -> list[dict[str, object]]:
    """Build a short hook, topic-specific middle action, and confident takeaway."""
    chunks = _story_chunks(narration)
    while len(chunks) < 3:
        chunks.append(chunks[-1] if chunks else title)
    phases: list[dict[str, object]] = []
    for index, chunk in enumerate(chunks[:3]):
        if index == 0:
            action = "hook"
        elif index == 2:
            action = "conclusion"
        else:
            action = classify_scene_action(Scene(title, chunk, "", "", []), index, 3)
            if action in {"hook", "conclusion"}:
                action = "explanation"
        phases.append({
            "start": round(duration * index / 3, 3),
            "end": round(duration * (index + 1) / 3, 3),
            "action": action,
            "prop": topic_prop_for_text(f"{title} {chunk}"),
            "variant": index % 2,
            "label": " ".join(chunk.split()[:8]).rstrip(".,;:") + ("…" if len(chunk.split()) > 8 else ""),
        })
    return phases


def teaser_script(episode: Episode, *, max_story_words: int = 115) -> tuple[str, list[str], list[str]]:
    """Select one complete, source-linked fact scene for a standalone Short."""
    candidates = []
    for index, scene in enumerate(episode.scenes):
        words = len(scene.narration.split())
        if 65 <= words <= max_story_words and scene.source_ids:
            middle_distance = abs(index - (len(episode.scenes) - 1) / 2)
            candidates.append((abs(words - 88) + middle_distance * 2, scene))
    if not candidates:
        raise RuntimeError("Could not find a complete 65-115 word fact scene for the standalone Short")
    _, chosen = min(candidates, key=lambda item: item[0])
    script = chosen.narration.strip()
    if not script or script[-1] not in ".!?":
        raise RuntimeError("The selected Short scene does not end with a complete sentence")
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", script) if part.strip()]
    chunks = [sentences[0]]
    if len(sentences) > 2:
        chunks.append(" ".join(sentences[1:-1]))
        chunks.append(sentences[-1])
    elif len(sentences) == 2:
        chunks.append(sentences[1])
    beats = []
    for chunk in chunks[:3]:
        words = chunk.split()
        beats.append(" ".join(words[:8]).rstrip(".,;:") + ("…" if len(words) > 8 else ""))
    return script, list(dict.fromkeys(chosen.source_ids)), beats


def _run(command: list[str], *, timeout: int = 3600) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f"Stickman Shorts command failed: {(result.stderr or result.stdout)[-2000:]}")
    return result


def _validate_output(video: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"ffprobe could not read the Shorts file: {result.stderr[-800:]}")
    try:
        data = json.loads(result.stdout)
        duration = float(data["format"]["duration"])
        streams = data["streams"]
        image = next(item for item in streams if item.get("codec_type") == "video")
        audio = next(item for item in streams if item.get("codec_type") == "audio")
    except (KeyError, StopIteration, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("Rendered Shorts file is missing expected video/audio metadata") from exc
    if image.get("codec_name") != "h264" or (image.get("width"), image.get("height")) != (1080, 1920):
        raise RuntimeError("Rendered Shorts file must be H.264 at 1080x1920")
    if image.get("avg_frame_rate") != "30/1" or audio.get("codec_name") != "aac":
        raise RuntimeError("Rendered Shorts file must be 30 fps H.264 with AAC audio")
    if not 29.8 <= duration <= 60.2:
        raise RuntimeError(f"Rendered Short duration is {duration:.2f}s, expected 30-60s")
    return duration


def validate_short_video(video: Path) -> float:
    return _validate_output(video)


def render_short(episode: Episode, tts: PiperTTS, work_dir: Path, category: str) -> Path:
    """Render a 30-60 second, self-contained portrait explainer from an audited scene."""
    short_dir = work_dir / "shorts"
    short_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    short_script, source_ids, beats = teaser_script(episode)
    narration_source = short_dir / "narration-source.wav"
    narration = short_dir / "narration.wav"
    captions = short_dir / "captions.srt"
    spec_path = short_dir / "visuals.json"
    video = work_dir / "episode-shorts.mp4"
    temporary_video = short_dir / "episode-shorts-rendering.mp4"

    duration = tts.synthesize_scene(short_script, narration_source)
    target_duration = min(SHORT_MAX_SECONDS, max(SHORT_MIN_SECONDS, duration))
    tempo = duration / target_duration if duration > target_duration else 1.0
    if tempo > 1.12:
        raise RuntimeError(f"Short narration is {duration:.1f}s; fitting it into 60 seconds would sound rushed")
    speech_duration = min(duration / tempo, target_duration)
    audio_filter = f"atempo={tempo:.6f},aresample=48000,apad,atrim=duration={target_duration:.3f}" if tempo != 1.0 else f"aresample=48000,apad,atrim=duration={target_duration:.3f}"
    _run([
        shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(narration_source),
        "-af", audio_filter,
        "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(narration),
    ])
    narration_source.unlink(missing_ok=True)

    subtitle_scene = Scene(
        heading=episode.title,
        narration=short_script,
        visual_prompt="",
        search_terms="",
        source_ids=source_ids,
        start=0.0,
        end=speech_duration,
    )
    build_srt([subtitle_scene], captions)

    phases = build_short_animation_phases(episode.title, short_script, target_duration)
    beats = [str(phase["label"]) for phase in phases]
    spec = {
        "title": episode.title,
        "category": category,
        "beats": beats,
        "phases": phases,
        "duration": target_duration,
    }
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for path in (spec_path, short_dir / "script.txt"):
        if path.name == "script.txt":
            path.write_text(short_script + "\n", encoding="utf-8")
        path.chmod(0o600)

    renderer = Path(__file__).with_name("render_stickman_short.swift")
    overlay_renderer = Path(__file__).with_name("render_stickman_overlay.swift")
    swift = shutil.which("swift")
    if not swift or not renderer.is_file() or not overlay_renderer.is_file():
        raise RuntimeError("Swift/AppKit and bundled stickman renderers are required for VIDEO_RENDER_STYLE=stickman_with_shorts")
    with tempfile.TemporaryDirectory(prefix="mysterymind-stickman-short-", dir="/private/tmp") as temporary:
        temp_dir = Path(temporary)
        frames = temp_dir / "frames"
        module_cache = temp_dir / "swift-module-cache"
        _run([
            swift, "-module-cache-path", str(module_cache), str(renderer),
            str(spec_path), str(captions), str(frames),
        ])
        _run([
            shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", "30", "-i", str(frames / "frame_%04d.png"),
            "-i", str(narration), "-t", str(target_duration), "-r", "30",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(temporary_video),
        ])

    final_duration = _validate_output(temporary_video)
    temporary_video.replace(video)
    video.chmod(0o600)
    manifest = {
        "title": episode.title,
        "duration_seconds": round(final_duration, 3),
        "resolution": "1080x1920",
        "fps": 30,
        "source_ids": source_ids,
        "narration": "Local configured Piper voice",
        "visual_style": "Standalone white-paper explainer with animated stickman and scene-specific vector beats",
        "upload_handled_by": "publishing pipeline after quality checks",
    }
    manifest_path = short_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest_path.chmod(0o600)
    return video
