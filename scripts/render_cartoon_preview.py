#!/usr/bin/env python3
"""Render a short Instabox proof using the narration-driven cartoon renderer.

The source episode and narration are supplied by the normal pipeline.  This
utility only retimes the existing scenes to a fixed one-minute preview so the
renderer can be verified without starting another trend/LLM/TTS job.
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from mysterymind.cartoon_documentary import CartoonDocumentaryRenderer
from mysterymind.models import Scene


def _srt_time(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"


def main() -> int:
    if len(sys.argv) != 4:
        raise SystemExit("usage: render_cartoon_preview.py EPISODE_JSON NARRATION_WAV OUTPUT_MP4")
    episode_path, source_audio, output = map(Path, sys.argv[1:])
    payload = json.loads(episode_path.read_text(encoding="utf-8"))
    source_scenes = [Scene(**item) for item in payload["scenes"]]
    if not source_scenes:
        raise RuntimeError("episode has no scenes")

    duration = 60.0
    segment = duration / len(source_scenes)
    scenes = [replace(scene, start=index * segment, end=(index + 1) * segment)
              for index, scene in enumerate(source_scenes)]
    work_dir = output.parent / (output.stem + "-work")
    work_dir.mkdir(parents=True, exist_ok=True)
    audio_path = work_dir / "narration-60s.wav"
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source_audio), "-t", str(duration), "-ar", "48000", "-ac", "2",
        str(audio_path),
    ], check=True)

    subtitle_path = work_dir / "captions.srt"
    with subtitle_path.open("w", encoding="utf-8") as handle:
        for index, scene in enumerate(scenes, start=1):
            words = f"{scene.heading}: " + " ".join(scene.narration.split()[:10])
            handle.write(f"{index}\n{_srt_time(scene.start)} --> {_srt_time(scene.end)}\n{words}\n\n")

    renderer = CartoonDocumentaryRenderer(render_fps=12)
    renderer.render(
        scenes, audio_path, subtitle_path, output, work_dir,
        category=payload.get("category_id", "documentary"),
        job_id="instabox-cartoon-1min",
    )
    diagnostics = work_dir / "cartoon-documentary" / "runtime-diagnostics.json"
    print(json.dumps({"output": str(output), "diagnostics": str(diagnostics), "scene_count": len(scenes)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
