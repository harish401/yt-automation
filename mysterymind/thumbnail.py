from __future__ import annotations

import shutil
import subprocess
import html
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
    try:
        render_native_cards([card_spec], work_dir)
    except RuntimeError as exc:
        # The production renderer also runs on Linux Instabox boxes, where
        # Apple's AppKit/Swift card renderer is unavailable. Keep the same
        # branded thumbnail contract with a portable SVG fallback.
        if "Swift is required" not in str(exc):
            raise
        import cairosvg
        title_text = html.escape(title[:80])
        eyebrow_text = html.escape(card_spec["eyebrow"][:90])
        subtitle_text = html.escape((subtitle or "").strip()[:120])
        svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720">
<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#080B16"/><stop offset="1" stop-color="#173B4A"/></linearGradient></defs>
<rect width="1280" height="720" fill="url(#bg)"/><circle cx="1010" cy="170" r="240" fill="#E4B85E" opacity=".12"/>
<text x="72" y="90" fill="#E4B85E" font-family="Arial,sans-serif" font-size="22" font-weight="700">{eyebrow_text}</text>
<rect x="72" y="128" width="170" height="6" fill="#E4B85E"/>
<text x="72" y="300" fill="#F6F1E7" font-family="Arial,sans-serif" font-size="64" font-weight="700">{title_text}</text>
<text x="72" y="610" fill="#C9D4D8" font-family="Arial,sans-serif" font-size="26">{subtitle_text}</text>
<text x="72" y="670" fill="#E4B85E" font-family="Arial,sans-serif" font-size="20">SOURCE-FIRST DOCUMENTARY  •  MYSTERYMIND</text>
</svg>'''
        cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(card), output_width=1280, output_height=720)
    executable = shutil.which(ffmpeg) or ffmpeg
    result = subprocess.run(
        [executable, "-hide_banner", "-loglevel", "error", "-y", "-i", str(card), "-vf", "scale=1280:720:flags=lanczos", "-frames:v", "1", "-q:v", "2", str(output)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    if result.returncode or not output.is_file():
        raise RuntimeError(f"Thumbnail JPEG conversion failed: {result.stderr[-1000:]}")
    output.chmod(0o600)
