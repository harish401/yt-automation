from __future__ import annotations

import json
import logging
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from .config import Settings
from .models import Scene
from .utils import word_count


logger = logging.getLogger("mysterymind.tts")


def piper_command(settings: Settings) -> list[str]:
    """Resolve Piper from the project venv even when that venv is not activated."""
    command = shlex.split(settings.piper_bin)
    if not command:
        return []
    executable = Path(command[0]).expanduser()
    if executable.is_absolute():
        return command
    if len(executable.parts) > 1:
        project_path = settings.root / executable
        if project_path.is_file():
            command[0] = str(project_path.resolve())
            return command
    venv_path = settings.root / ".venv" / "bin" / executable.name
    if venv_path.is_file():
        command[0] = str(venv_path)
        return command
    found = shutil.which(command[0])
    if found:
        command[0] = found
    return command


class PiperTTS:
    def __init__(self, settings: Settings):
        self.settings = settings

    def synthesize_scene(self, text: str, output: Path) -> float:
        if not self.settings.piper_model_path.is_file():
            raise RuntimeError(f"Piper voice model is missing: {self.settings.piper_model_path}; see docs/PIPER.md")
        if not self.settings.piper_model_card_path.is_file():
            raise RuntimeError(f"Piper voice MODEL_CARD is missing: {self.settings.piper_model_card_path}; verify and save the license card before generating narration")
        if not self.settings.piper_voice_license_approved:
            raise RuntimeError("Voice license has not been attested. Review the exact MODEL_CARD and set PIPER_VOICE_LICENSE_APPROVED=true only if the voice license permits your intended use.")
        output.parent.mkdir(parents=True, exist_ok=True)
        command = piper_command(self.settings)
        if not command:
            raise RuntimeError("PIPER_BIN is empty")
        command += ["--model", str(self.settings.piper_model_path), "--output_file", str(output), "--length-scale", str(self.settings.piper_length_scale)]
        try:
            completed = subprocess.run(command, input=text, text=True, capture_output=True, timeout=900, check=False)
        except FileNotFoundError as exc:
            raise RuntimeError(f"Piper executable not found ({command[0]}); install the local Piper extra or correct PIPER_BIN") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Piper exceeded the 15-minute per-scene limit") from exc
        if completed.returncode != 0 or not output.is_file():
            raise RuntimeError(f"Piper synthesis failed (exit {completed.returncode}): {completed.stderr[-1200:]}")
        return probe_duration(output)

    def synthesize(self, scenes: list[Scene], work_dir: Path, *, job_id: str | None = None) -> tuple[list[Path], list[float]]:
        audio_dir = work_dir / "audio" / "scenes"
        paths, durations = [], []
        for index, scene in enumerate(scenes, start=1):
            path = audio_dir / f"scene_{index:02d}.wav"
            started = time.monotonic()
            logger.info(
                "narration scene synthesis started",
                extra={"job_id": job_id, "stage": "narration", "event": "tts_scene_started", "scene": index, "scene_count": len(scenes), "word_count": word_count(scene.narration)},
            )
            duration = self.synthesize_scene(scene.narration, path)
            logger.info(
                "narration scene synthesis completed",
                extra={"job_id": job_id, "stage": "narration", "event": "tts_scene_completed", "scene": index, "scene_count": len(scenes), "duration_seconds": round(duration, 1), "elapsed_seconds": round(time.monotonic() - started, 1), "bytes": path.stat().st_size},
            )
            durations.append(duration)
            paths.append(path)
        return paths, durations


def probe_duration(media: Path, ffprobe: str = "ffprobe") -> float:
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(media)],
        capture_output=True, text=True, timeout=20, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe could not read {media.name}: {result.stderr[-800:]}")
    try:
        duration = float(json.loads(result.stdout)["format"]["duration"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"ffprobe did not report a duration for {media.name}") from exc
    if duration <= 0:
        raise RuntimeError("Media duration must be positive")
    return duration


def concatenate_wav(paths: list[Path], output: Path, ffmpeg: str = "ffmpeg") -> None:
    if not paths:
        raise ValueError("No narration clips to concatenate")
    output.parent.mkdir(parents=True, exist_ok=True)
    inputs: list[str] = []
    filters: list[str] = []
    labels = []
    for i, path in enumerate(paths):
        inputs += ["-i", str(path)]
        filters.append(f"[{i}:a]aformat=sample_rates=22050:channel_layouts=mono[a{i}]")
        labels.append(f"[a{i}]")
    filters.append("".join(labels) + f"concat=n={len(paths)}:v=0:a=1[out]")
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *inputs, "-filter_complex", ";".join(filters), "-map", "[out]", "-c:a", "pcm_s16le", str(output)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=1800, check=False)
    if result.returncode:
        raise RuntimeError(f"FFmpeg could not concatenate Piper narration: {result.stderr[-1500:]}")


def adjust_audio_length(source: Path, target: Path, target_seconds: float | None = None, *, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe") -> tuple[float, float, float]:
    """Normalize audio without cutting narration; optionally fit an explicit target."""
    duration = probe_duration(source, ffprobe)
    atempo = duration / target_seconds if target_seconds else 1.0
    if target_seconds and not 0.78 <= atempo <= 1.25:
        raise RuntimeError(f"Narration is {duration:.1f}s; reaching {target_seconds:.1f}s needs atempo={atempo:.2f}, outside safe range. Regenerate the script/audio.")
    target.parent.mkdir(parents=True, exist_ok=True)
    audio_filter = "aresample=48000" if not target_seconds else f"atempo={atempo:.6f},aresample=48000,apad,atrim=duration={target_seconds:.3f}"
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-af", audio_filter, "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(target)],
        capture_output=True, text=True, timeout=1800, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Could not fit narration duration: {result.stderr[-1200:]}")
    final_duration = probe_duration(target, ffprobe)
    if target_seconds and abs(final_duration - target_seconds) > 1.0:
        raise RuntimeError(f"Adjusted narration duration is {final_duration:.1f}s, expected {target_seconds:.1f}s")
    return duration, final_duration, atempo
