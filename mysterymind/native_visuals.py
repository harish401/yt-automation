from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .models import Scene
from .editorial_storyboard import storyboard_for_scenes


@dataclass(frozen=True)
class Caption:
    start: float
    end: float
    text: str


def earth_globe_is_explicit(scene: Scene) -> bool:
    """Only draw an Earth globe when the scene itself explicitly names one."""
    topic_text = " ".join((scene.heading, scene.visual_prompt)).lower()
    if scene.heading.strip().lower() in {"earth", "the earth", "planet earth"}:
        return True
    return bool(re.search(
        r"\bplanet earth\b|\bearth(?:'s)?\s+(?:core|crust|surface|interior|atmosphere|orbit|formation|magnetic field|climate|science|history)\b|\bearth from space\b|\bmap of earth\b|\bglobe\b",
        topic_text,
    ))


def read_srt(path: Path) -> list[Caption]:
    raw = path.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(?m)^\d+\s*\n(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*"
        r"(\d{2}:\d{2}:\d{2},\d{3})[^\n]*\n(.*?)(?=\n\s*\n|\Z)",
        re.S,
    )

    def seconds(value: str) -> float:
        hours, minutes, remain = value.replace(",", ".").split(":")
        return int(hours) * 3600 + int(minutes) * 60 + float(remain)

    return [
        Caption(seconds(start), seconds(end), " ".join(text.splitlines()).strip())
        for start, end, text in pattern.findall(raw)
        if text.strip() and seconds(end) > seconds(start)
    ]


def render_native_cards(cards: list[dict], work_dir: Path, swift: str = "swift") -> None:
    """Render text-bearing PNG cards with macOS AppKit (works without FFmpeg text filters)."""
    executable = shutil.which(swift)
    if not executable:
        raise RuntimeError("Swift is required for original graphics and burned-in captions on macOS")
    script = Path(__file__).with_name("render_cards.swift")
    if not script.is_file():
        raise RuntimeError(f"Bundled native card renderer is missing: {script}")
    work_dir.mkdir(parents=True, exist_ok=True)
    module_cache = work_dir / "swift-module-cache"
    module_cache.mkdir(parents=True, exist_ok=True)
    spec = work_dir / "native-cards.json"
    spec.write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")
    spec.chmod(0o600)
    try:
        result = subprocess.run(
            [executable, "-module-cache-path", str(module_cache), str(script), str(spec)], capture_output=True, text=True,
            timeout=240, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Native AppKit card rendering exceeded four minutes") from exc
    if result.returncode:
        raise RuntimeError(f"Native AppKit card rendering failed: {(result.stderr or result.stdout)[-2000:]}")
    missing = [card["path"] for card in cards if not Path(card["path"]).is_file()]
    if missing:
        raise RuntimeError(f"Native card renderer did not create {len(missing)} requested PNG file(s)")
    wrong_size: list[str] = []
    for card in cards:
        path = Path(card["path"])
        try:
            header = path.read_bytes()[:24]
            width = int.from_bytes(header[16:20], "big")
            height = int.from_bytes(header[20:24], "big")
        except OSError:
            width = height = 0
        if (width, height) != (card["width"], card["height"]):
            wrong_size.append(f"{path.name}: got {width}x{height}, expected {card['width']}x{card['height']}")
    if wrong_size:
        raise RuntimeError("Native card output dimensions are wrong: " + "; ".join(wrong_size[:5]))


def scene_cards(scenes: list[Scene], category: str, visual_dir: Path, *, style: str = "legacy") -> list[Path]:
    paths = [visual_dir / f"scene_{index + 1:02}.png" for index in range(len(scenes))]
    storyboard = storyboard_for_scenes(scenes)
    specs = [
        {
            "path": str(path), "width": 1920, "height": 1080,
            "kind": ("editorial_scene_overlay" if style == "editorial" else "scene_overlay")
                   if scene.asset_path and Path(scene.asset_path).is_file() else "scene",
            "style": style,
            "eyebrow": f"{category}  •  MYSTERYMIND",
            "title": scene.heading,
            "visual_prompt": scene.visual_prompt,
            "visual_kind": storyboard[index].kind,
            "metric_values": list(storyboard[index].values),
            "metric_labels": list(storyboard[index].labels),
            "globe_allowed": earth_globe_is_explicit(scene),
        }
        for index, (scene, path) in enumerate(zip(scenes, paths))
    ]
    render_native_cards(specs, visual_dir)
    return paths


def caption_cards(captions: list[Caption], visual_dir: Path, *, style: str = "legacy") -> list[Path]:
    paths = [visual_dir / f"caption_{index + 1:03}.png" for index in range(len(captions))]
    specs = [
        {"path": str(path), "width": 1720, "height": 160, "kind": "caption", "style": style, "title": cue.text}
        for path, cue in zip(paths, captions)
    ]
    if specs:
        render_native_cards(specs, visual_dir)
    return paths
