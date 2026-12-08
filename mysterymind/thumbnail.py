from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .native_visuals import render_native_cards


def create_thumbnail(
    title: str,
    output: Path,
    work_dir: Path,
    ffmpeg: str = "ffmpeg",
    *,
    background_path: Path | None = None,
    eyebrow: str | None = None,
    subtitle: str | None = None,
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    card = work_dir / "thumbnail-card.png"
    card_spec = {
        "path": str(card), "width": 1280, "height": 720, "kind": "thumbnail",
        "eyebrow": eyebrow or "MYSTERYMIND  •  EDUCATIONAL DOCUMENTARY",
        "title": title,
        "subtitle": subtitle or "",
    }
    if background_path is not None:
        if not background_path.is_file():
            raise FileNotFoundError(f"Thumbnail background image is missing: {background_path}")
        card_spec["background_path"] = str(background_path.resolve())
        card_spec["subtitle"] = subtitle
    render_native_cards([card_spec], work_dir)
    executable = shutil.which(ffmpeg) or ffmpeg
    result = subprocess.run(
        [executable, "-hide_banner", "-loglevel", "error", "-y", "-i", str(card), "-vf", "scale=1280:720:flags=lanczos", "-frames:v", "1", "-q:v", "2", str(output)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    if result.returncode or not output.is_file():
        raise RuntimeError(f"Thumbnail JPEG conversion failed: {result.stderr[-1000:]}")
    output.chmod(0o600)
