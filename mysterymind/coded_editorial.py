from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .editorial_storyboard import storyboard_for_narration
from .models import Scene
from .native_visuals import read_srt


class CodedEditorialRenderer:
    """Render a stock-free, script-driven editorial documentary timeline."""

    def __init__(self, ffmpeg: str = "ffmpeg", swift: str = "swift"):
        self.ffmpeg = shutil.which(ffmpeg) or ffmpeg
        self.swift = shutil.which(swift) or swift
        self.script = Path(__file__).with_name("render_coded_editorial.swift")

    def render(self, scenes: list[Scene], audio_path: Path, subtitle_path: Path, output: Path, work_dir: Path, category: str, *, job_id: str | None = None) -> None:
        if not scenes or not audio_path.is_file() or not subtitle_path.is_file():
            raise RuntimeError("Coded editorial renderer requires scenes, narration audio, and subtitles")
        if not self.script.is_file():
            raise RuntimeError(f"Coded editorial Swift renderer is missing: {self.script}")
        duration = max(scene.end for scene in scenes)
        captions = read_srt(subtitle_path)
        beats = storyboard_for_narration(scenes, captions)
        timeline = {
            "duration": duration,
            "beats": [
                {"start": beat.start, "end": beat.end, "title": beat.title,
                 "kind": beat.kind, "values": list(beat.values), "voice_text": beat.voice_text}
                for beat in beats
            ],
            "captions": [{"start": cue.start, "end": cue.end, "text": cue.text} for cue in captions],
        }
        root = work_dir / "coded-editorial"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        timeline_path = root / "timeline.json"
        silent_video = root / "visuals-only.mp4"
        timeline_path.write_text(json.dumps(timeline, ensure_ascii=False), encoding="utf-8")
        timeline_path.chmod(0o600)
        result = subprocess.run(
            [self.swift, str(self.script), str(timeline_path), str(silent_video)],
            capture_output=True, text=True, timeout=7200, check=False,
        )
        if result.returncode:
            raise RuntimeError(f"Coded editorial rendering failed: {(result.stderr or result.stdout)[-2400:]}")
        output.parent.mkdir(parents=True, exist_ok=True)
        mux = subprocess.run(
            [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(silent_video), "-i", str(audio_path),
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(output)],
            capture_output=True, text=True, timeout=1800, check=False,
        )
        if mux.returncode:
            raise RuntimeError(f"Coded editorial audio mux failed: {mux.stderr[-1800:]}")
