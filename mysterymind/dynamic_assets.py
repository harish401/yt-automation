from __future__ import annotations

import math
import base64
import mimetypes
from functools import lru_cache
from pathlib import Path
from typing import Callable

import svgwrite


AssetDrawer = Callable[[svgwrite.container.Group, float, float, float], None]


def _line(group, points, stroke="#F6F1E7", width=8, **kwargs):
    group.add(svgwrite.shapes.Polyline(points=points, fill="none", stroke=stroke, stroke_width=width, stroke_linecap="round", stroke_linejoin="round", **kwargs))


def _rect(group, x, y, width, height, fill, rx=0, stroke="none", stroke_width=0, **kwargs):
    group.add(svgwrite.shapes.Rect(insert=(x, y), size=(width, height), rx=rx, ry=rx, fill=fill, stroke=stroke, stroke_width=stroke_width, **kwargs))


def _circle(group, x, y, radius, fill, stroke="none", stroke_width=0, **kwargs):
    group.add(svgwrite.shapes.Circle(center=(x, y), r=radius, fill=fill, stroke=stroke, stroke_width=stroke_width, **kwargs))


def _text(group, value, x, y, size=28, fill="#F6F1E7", anchor="middle", weight="bold"):
    group.add(svgwrite.text.Text(str(value)[:80], insert=(x, y), fill=fill, font_size=size, font_weight=weight, text_anchor=anchor))


def _train(group, cx, cy, scale, t):
    _rect(group, cx - 250, cy - 100, 500, 170, "#D94F45", 24, "#F6F1E7", 8)
    _rect(group, cx - 105, cy - 45, 100, 65, "#10283A", 10, "#7EE6E1", 5)
    _rect(group, cx + 20, cy - 45, 100, 65, "#10283A", 10, "#7EE6E1", 5)
    _rect(group, cx + 155, cy - 95, 65, 165, "#B83A3A", 10)
    for wheel_x in (cx - 155, cx + 155):
        _circle(group, wheel_x, cy + 90, 35, "#182432", "#E4B85E", 8)
    _line(group, [(cx - 285, cy + 70), (cx + 285, cy + 70)], "#E4B85E", 8)
    _text(group, "TRAIN", cx, cy - 115, 22, "#E4B85E")


def _tunnel(group, cx, cy, scale, t):
    _rect(group, cx - 580, cy - 310, 1160, 620, "#081320", 40, "#41627A", 10)
    for radius in (500, 390, 280):
        group.add(svgwrite.shapes.Ellipse(center=(cx, cy + 20), r=(radius, radius * 0.58), fill="none", stroke="#28465D", stroke_width=12))
    _circle(group, cx, cy + 20, 90, "#F8C85B", "#F6F1E7", 6, opacity=0.35 + 0.2 * math.sin(t * 5))


def _tracks(group, cx, cy, scale, t):
    _line(group, [(cx - 580, cy - 90), (cx + 580, cy + 90)], "#E3B55A", 10)
    _line(group, [(cx - 580, cy + 40), (cx + 580, cy + 220)], "#E3B55A", 10)
    for i in range(-5, 6):
        x = cx + i * 110
        y = cy + i * 16
        _line(group, [(x - 35, y - 72), (x + 35, y + 72)], "#8BA1A9", 7)


def _building(group, cx, cy, scale, t):
    _rect(group, cx - 230, cy - 230, 460, 430, "#2A5B79", 18, "#E9C46A", 7)
    group.add(svgwrite.shapes.Polygon(points=[(cx - 280, cy - 230), (cx, cy - 390), (cx + 280, cy - 230)], fill="#D56A4D", stroke="#F6F1E7", stroke_width=7))
    for row in range(3):
        for col in range(3):
            _rect(group, cx - 160 + col * 120, cy - 150 + row * 110, 60, 60, "#7EE6E1", 8)


def _operator(group, cx, cy, scale, t):
    _circle(group, cx, cy - 100, 48, "#F0B37E", "#10283A", 7)
    _line(group, [(cx, cy - 50), (cx, cy + 130)], "#F6F1E7", 18)
    _line(group, [(cx, cy + 10), (cx - 100, cy + 80), (cx - 125, cy + 20)], "#F6F1E7", 14)
    _line(group, [(cx, cy + 10), (cx + 105, cy + 50), (cx + 145, cy - 20)], "#F6F1E7", 14)
    _line(group, [(cx, cy + 130), (cx - 75, cy + 250)], "#F6F1E7", 14)
    _line(group, [(cx, cy + 130), (cx + 80, cy + 245)], "#F6F1E7", 14)


def _monitor(group, cx, cy, scale, t):
    _rect(group, cx - 250, cy - 150, 500, 300, "#10283A", 20, "#7EE6E1", 8)
    _line(group, [(cx - 190, cy + 20), (cx - 80, cy - 50), (cx + 30, cy + 30), (cx + 170, cy - 90)], "#E4B85E", 9)
    _circle(group, cx + 170, cy - 90, 14, "#F26B5B")
    _text(group, "CONTROL", cx, cy - 185, 24, "#E4B85E")


def _warning_light(group, cx, cy, scale, t):
    _rect(group, cx - 62, cy - 35, 124, 70, "#3F4D57", 14)
    _circle(group, cx, cy, 24, "#EF4F4F" if t > 0.35 else "#E4B85E", "#F6F1E7", 5)


def _documents(group, cx, cy, scale, t):
    for offset, colour in ((-45, "#F6F1E7"), (0, "#E8D8B7"), (45, "#D8C39A")):
        _rect(group, cx + offset - 90, cy - 120, 180, 240, colour, 10, "#10283A", 5)
        for row in range(4):
            _line(group, [(cx + offset - 60, cy - 60 + row * 38), (cx + offset + 55, cy - 60 + row * 38)], "#45606B", 5)


def _investigation_table(group, cx, cy, scale, t):
    _rect(group, cx - 430, cy - 100, 860, 180, "#6B4436", 18, "#E4B85E", 8)
    _line(group, [(cx - 350, cy + 80), (cx - 390, cy + 260)], "#4B3028", 20)
    _line(group, [(cx + 350, cy + 80), (cx + 390, cy + 260)], "#4B3028", 20)
    _line(group, [(cx - 290, cy - 40), (cx + 290, cy - 40)], "#D7A36C", 5)


def _money(group, cx, cy, scale, t):
    _rect(group, cx - 125, cy - 80, 250, 160, "#3E9C77", 18, "#F6F1E7", 7)
    _circle(group, cx, cy, 44, "#E4B85E", "#10283A", 5)
    _text(group, "$", cx, cy + 18, 48, "#10283A")


def _magnifier(group, cx, cy, scale, t):
    _circle(group, cx - 35, cy - 35, 66, "none", "#7EE6E1", 10)
    _line(group, [(cx + 12, cy + 12), (cx + 130, cy + 130)], "#E4B85E", 18)


def _map(group, cx, cy, scale, t):
    _rect(group, cx - 360, cy - 220, 720, 440, "#123C4A", 28, "#7EE6E1", 8)
    for i in range(4):
        _line(group, [(cx - 310, cy - 150 + i * 90), (cx + 300, cy - 80 + i * 70)], "#4E8991", 5)


def _route(group, cx, cy, scale, t):
    points = [(cx - 280, cy + 130), (cx - 100, cy - 40), (cx + 80, cy + 80), (cx + 260, cy - 130)]
    _line(group, points, "#F26B5B", 12)
    for point in points:
        _circle(group, point[0], point[1], 18, "#E4B85E", "#10283A", 5)


def _clock(group, cx, cy, scale, t):
    _circle(group, cx, cy, 150, "#10283A", "#E4B85E", 10)
    angle = t * 2.4
    _line(group, [(cx, cy), (cx + math.cos(angle) * 100, cy + math.sin(angle) * 100)], "#F6F1E7", 10)
    _line(group, [(cx, cy), (cx + math.cos(angle * 0.25) * 70, cy + math.sin(angle * 0.25) * 70)], "#F26B5B", 8)


def _weather(group, cx, cy, scale, t):
    _circle(group, cx - 120, cy, 80, "#6D91B5")
    _circle(group, cx, cy - 35, 105, "#6D91B5")
    _circle(group, cx + 120, cy, 75, "#6D91B5")
    for x in (-90, 0, 90):
        _line(group, [(cx + x, cy + 90), (cx + x - 25, cy + 150)], "#7EE6E1", 8)


def _lightning(group, cx, cy, scale, t):
    points = [(cx, cy - 190), (cx - 70, cy - 25), (cx + 20, cy - 25), (cx - 100, cy + 190), (cx - 10, cy + 55), (cx - 55, cy + 55)]
    group.add(svgwrite.shapes.Polyline(points=points, fill="none", stroke="#E4B85E", stroke_width=18, stroke_linejoin="round", opacity=0.7 + 0.3 * math.sin(t * 12)))


def _road(group, cx, cy, scale, t):
    group.add(svgwrite.shapes.Polygon(points=[(cx - 230, cy + 260), (cx + 230, cy + 260), (cx + 70, cy - 260), (cx - 70, cy - 260)], fill="#29313D"))
    for y in range(-180, 240, 90):
        _line(group, [(cx - 10, cy + y), (cx + 10, cy + y + 45)], "#E4B85E", 12)


def _board(group, cx, cy, scale, t):
    _rect(group, cx - 360, cy - 220, 720, 440, "#10283A", 24, "#E4B85E", 8)
    for row in range(4):
        _line(group, [(cx - 280, cy - 130 + row * 80), (cx + 230, cy - 130 + row * 80)], "#7EE6E1" if row < 2 else "#F6F1E7", 7)


def _rocket(group, cx, cy, scale, t):
    group.add(svgwrite.shapes.Ellipse(center=(cx, cy - 35), r=(72, 190), fill="#DCEAF0", stroke="#E4B85E", stroke_width=8))
    group.add(svgwrite.shapes.Polygon(points=[(cx - 72, cy - 150), (cx, cy - 270), (cx + 72, cy - 150)], fill="#F26B5B", stroke="#F6F1E7", stroke_width=7))
    _circle(group, cx, cy - 70, 28, "#10283A", "#7EE6E1", 6)
    group.add(svgwrite.shapes.Polygon(points=[(cx - 70, cy + 60), (cx - 145, cy + 135), (cx - 55, cy + 110)], fill="#F26B5B"))
    group.add(svgwrite.shapes.Polygon(points=[(cx + 70, cy + 60), (cx + 145, cy + 135), (cx + 55, cy + 110)], fill="#F26B5B"))
    flame = 90 + 24 * math.sin(t * 8)
    group.add(svgwrite.shapes.Polygon(points=[(cx - 38, cy + 145), (cx, cy + 145 + flame), (cx + 38, cy + 145)], fill="#E4B85E", opacity=0.9))
    _text(group, "ROMAN", cx, cy - 310, 22, "#E4B85E")


def _launch_pad(group, cx, cy, scale, t):
    _rect(group, cx - 250, cy + 110, 500, 55, "#45525E", 8, "#7EE6E1", 5)
    _line(group, [(cx - 210, cy + 110), (cx - 260, cy + 270)], "#7EE6E1", 12)
    _line(group, [(cx + 210, cy + 110), (cx + 260, cy + 270)], "#7EE6E1", 12)
    for x in (-170, -55, 60, 175):
        _line(group, [(cx + x, cy + 110), (cx + x, cy - 120)], "#8BA1A9", 8)
    _text(group, "LAUNCH PAD", cx, cy + 230, 22, "#E4B85E")


def _telescope(group, cx, cy, scale, t):
    group.add(svgwrite.shapes.Rect(insert=(cx - 210, cy - 55), size=(420, 110), rx=45, fill="#B7C8D0", stroke="#F6F1E7", stroke_width=8, transform=f"rotate({-12 + 3 * math.sin(t):.2f},{cx},{cy})"))
    _circle(group, cx - 170, cy, 54, "#10283A", "#7EE6E1", 8)
    _line(group, [(cx + 10, cy + 45), (cx + 80, cy + 220)], "#E4B85E", 16)
    _line(group, [(cx - 80, cy + 35), (cx - 150, cy + 220)], "#E4B85E", 16)
    _line(group, [(cx - 155, cy + 220), (cx + 120, cy + 220)], "#E4B85E", 14)
    _text(group, "SPACE TELESCOPE", cx, cy - 115, 22, "#E4B85E")


def _galaxy(group, cx, cy, scale, t):
    for rx, ry, opacity in ((230, 75, 0.35), (170, 55, 0.55), (105, 35, 0.85)):
        group.add(svgwrite.shapes.Ellipse(center=(cx, cy), r=(rx, ry), fill="none", stroke="#7EE6E1", stroke_width=16, opacity=opacity, transform=f"rotate({-18 + 4 * math.sin(t * 0.6):.2f},{cx},{cy})"))
    _circle(group, cx, cy, 42, "#E4B85E", "#F6F1E7", 6)
    _text(group, "GALAXY", cx, cy + 150, 22, "#E4B85E")


def _asteroid(group, cx, cy, scale, t):
    points = [(cx - 90, cy - 30), (cx - 35, cy - 105), (cx + 60, cy - 95), (cx + 110, cy - 5), (cx + 40, cy + 85), (cx - 65, cy + 80)]
    group.add(svgwrite.shapes.Polygon(points=points, fill="#8B7465", stroke="#F6F1E7", stroke_width=7))
    for dx, dy in ((-35, -10), (30, 30), (55, -40)):
        _circle(group, cx + dx, cy + dy, 13, "#5C4B42")
    _text(group, "NEAR-EARTH OBJECT", cx, cy + 145, 18, "#E4B85E")


DRAWERS: dict[str, AssetDrawer] = {
    "train": _train, "tunnel": _tunnel, "tracks": _tracks, "building": _building,
    "house": _building, "operator": _operator, "monitor": _monitor,
    "control_room": _monitor, "warning_light": _warning_light, "documents": _documents, "investigation_table": _investigation_table,
    "money": _money, "magnifying_glass": _magnifier, "map": _map, "route": _route,
    "clock": _clock, "weather": _weather, "lightning": _lightning, "road": _road,
    "documentary_board": _board, "rocket": _rocket, "launch_pad": _launch_pad,
    "telescope": _telescope, "galaxy": _galaxy, "asteroid": _asteroid,
}


def known_assets() -> set[str]:
    return set(DRAWERS)


def draw_asset(drawing: svgwrite.Drawing, asset: str, x: float, y: float, scale: float = 1.0,
               rotation: float = 0.0, opacity: float = 1.0, clock: float = 0.0) -> bool:
    drawer = DRAWERS.get(asset)
    if drawer is None:
        return False
    group = svgwrite.container.Group(transform=f"translate({x:.2f},{y:.2f}) rotate({rotation:.2f}) scale({scale:.4f})", opacity=max(0.0, min(1.0, opacity)))
    drawer(group, 0.0, 0.0, 1.0, clock)
    drawing.add(group)
    return True


@lru_cache(maxsize=128)
def image_href(path: str | Path) -> str:
    image_path = Path(path).resolve()
    # CairoSVG does not reliably load local file:// URLs when rendering from
    # an in-memory SVG. Embed the downloaded scene image so the final frame
    # cannot silently lose the correlated visual.
    payload = base64.b64encode(image_path.read_bytes()).decode("ascii")
    mime = mimetypes.guess_type(image_path.name)[0] or "image/jpeg"
    return f"data:{mime};base64,{payload}"


def draw_image(drawing: svgwrite.Drawing, path: str | Path, x: float, y: float,
               scale: float = 1.0, rotation: float = 0.0, opacity: float = 1.0) -> bool:
    image_path = Path(path)
    if not image_path.is_file():
        return False
    group = svgwrite.container.Group(transform=f"translate({x:.2f},{y:.2f}) rotate({rotation:.2f}) scale({scale:.4f})", opacity=max(0.0, min(1.0, opacity)))
    group.add(svgwrite.image.Image(href=image_href(image_path), insert=(-960, -540), size=(1920, 1080), preserveAspectRatio="xMidYMid slice"))
    drawing.add(group)
    return True
