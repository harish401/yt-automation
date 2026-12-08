from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mysterymind.config import Settings
from mysterymind.models import Scene
from mysterymind.subtitles import build_srt
from mysterymind.tts import PiperTTS, probe_duration


SCRIPT = (
    "Warren Buffett's edge wasn't a hot stock tip. He looked for businesses he could understand, "
    "then asked how much cash they could produce. At Berkshire, insurance premiums often arrived "
    "before claims were paid. That created float: money available to invest while waiting. "
    "His advantage was patience: buy with care, give time to work. No magic, just a process "
    "repeated over decades. Watch the full Warren Buffett story."
)


def run(command: list[str], *, timeout: int = 1800) -> None:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"Command failed: {' '.join(command[:5])}\n{result.stderr[-2000:]}")


def main() -> None:
    settings = Settings.load(ROOT)
    out = settings.output_dir / "demos" / "buffett-stickman-shorts"
    frames = out / "frames"
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    out.chmod(0o700)
    frames.mkdir(parents=True, exist_ok=True, mode=0o700)

    script_path = out / "narration.txt"
    source_audio = out / "narration-original.wav"
    audio_path = out / "narration.wav"
    subtitles_path = out / "captions.srt"
    video_path = out / "demo-with-narration.mp4"
    silent_video_path = out / "demo.mp4"
    script_path.write_text(SCRIPT + "\n", encoding="utf-8")
    script_path.chmod(0o600)

    print("Generating local narration with the configured Piper voice...", flush=True)
    raw_duration = PiperTTS(settings).synthesize_scene(SCRIPT, source_audio)
    atempo = raw_duration / 30.0
    if not 0.88 <= atempo <= 1.15:
        raise RuntimeError(f"Narration is {raw_duration:.1f}s; would require an unnatural speed adjustment (atempo={atempo:.2f}).")
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source_audio),
        "-af", f"atempo={atempo:.6f},aresample=48000,apad,atrim=duration=30",
        "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(audio_path),
    ])
    source_audio.unlink(missing_ok=True)

    scene = Scene(
        heading="Warren Buffett's investing mindset",
        narration=SCRIPT,
        visual_prompt="Animated hand-drawn stickman with separate Warren Buffett-inspired finance infographic cards",
        search_terms="",
        source_ids=[],
        start=0.0,
        end=30.0,
    )
    build_srt([scene], subtitles_path)

    print("Rendering 900 animated 1080x1920 frames...", flush=True)
    run([
        "swift", "-module-cache-path", "/private/tmp/stickman-demo-swift-cache",
        str(ROOT / "scripts" / "render_stickman_demo.swift"), str(frames), "-1", str(subtitles_path),
    ], timeout=3600)

    print("Encoding the vertical 30-second preview...", flush=True)
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-framerate", "30", "-i", str(frames / "frame_%04d.png"),
        "-i", str(audio_path),
        "-t", "30", "-r", "30", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart",
        str(video_path),
    ], timeout=3600)
    final_duration = probe_duration(video_path)
    if abs(final_duration - 30.0) > 0.15:
        raise RuntimeError(f"Rendered demo duration is {final_duration:.2f}s, expected 30s")
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_path),
        "-map", "0:v:0", "-c:v", "copy", "-an", "-movflags", "+faststart", str(silent_video_path),
    ])
    silent_duration = probe_duration(silent_video_path)

    manifest = {
        "title": "Warren Buffett's Investing Mindset | 30s Stickman Shorts Demo",
        "duration_seconds": round(final_duration, 3),
        "resolution": "1080x1920",
        "fps": 30,
        "silent_demo": silent_video_path.name,
        "narrated_comparison": video_path.name,
        "voice": "Local configured Piper voice",
        "visuals": "Locally drawn animated vectors; no stock images or paid image-generation calls",
        "youtube_upload": False,
        "production_pipeline_changed": False,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for path in out.iterdir():
        if path.is_file():
            path.chmod(0o600)
    shutil.rmtree(frames)
    print(
        f"Created silent {silent_video_path} ({silent_video_path.stat().st_size / 1_000_000:.1f} MB, {silent_duration:.2f}s) "
        f"and narrated comparison {video_path} ({video_path.stat().st_size / 1_000_000:.1f} MB)",
        flush=True,
    )


if __name__ == "__main__":
    main()
