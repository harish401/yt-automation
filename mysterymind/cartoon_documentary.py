"""Narration-driven flat 2D documentary renderer.

This renderer is intentionally different from the stock-image and board
renderers.  It draws a small scene graph with Pillow on every frame: people,
rooms, maps, charts, devices, planets and research objects are composed from
independent primitives and animated through short phases.  The scene metadata
still comes from the source-backed episode, so this is a visual treatment, not
a second script generator.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .models import Scene
from .native_visuals import read_srt


W, H = 1280, 720
FPS = 12
TRANSITION = 0.38
_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = list(_FONT_CANDIDATES)
    if bold:
        candidates = [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ] + candidates
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, max(10, int(size)))
        except OSError:
            continue
    return ImageFont.load_default()


class _Canvas:
    def __init__(self, background: tuple[int, int, int]) -> None:
        self.image = Image.new("RGBA", (W, H), background + (255,))
        self.draw = ImageDraw.Draw(self.image, "RGBA")

    def rect(self, box, fill, radius: int = 0, outline=None, width: int = 1):
        box = tuple(int(value) for value in box)
        if radius:
            self.draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)
        else:
            self.draw.rectangle(box, fill=fill, outline=outline, width=width)

    def ellipse(self, box, fill, outline=None, width: int = 1):
        self.draw.ellipse(tuple(int(value) for value in box), fill=fill, outline=outline, width=width)

    def line(self, points, fill, width: int = 1):
        self.draw.line([(int(x), int(y)) for x, y in points], fill=fill, width=max(1, int(width)), joint="curve")

    def arc(self, box, start: float, end: float, *, fill, width: int = 1):
        self.draw.arc(tuple(int(value) for value in box), start=start, end=end, fill=fill, width=max(1, int(width)))

    def polygon(self, points, fill):
        self.draw.polygon([(int(x), int(y)) for x, y in points], fill=fill)

    def text(self, x: float, y: float, value: str, size: int, fill, *, anchor: str = "mm", bold: bool = False):
        self.draw.text((int(x), int(y)), str(value), font=_font(size, bold), fill=fill, anchor=anchor)


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    amount = max(0.0, min(1.0, amount))
    return tuple(int(x + (y - x) * amount) for x, y in zip(a, b))


def _theme(scene: Scene) -> str:
    text = " ".join((scene.heading, scene.narration, scene.visual_prompt, scene.search_terms)).lower()
    if any(word in text for word in ("appa", "father", "baby", "parent", "pregnan", "marriage", "kalyan", "family", "குழந்தை", "அப்பா")):
        return "family"
    if any(word in text for word in ("rocket", "space", "galaxy", "planet", "nasa", "satellite", "star", "விண்")):
        return "space"
    if any(word in text for word in ("brain", "hormone", "health", "body", "science", "research", "medical", "மூளை", "அறிவியல்")):
        return "science"
    if any(word in text for word in ("money", "market", "stock", "finance", "revenue", "investment", "economy", "விலை")):
        return "finance"
    if any(word in text for word in ("map", "country", "border", "war", "politic", "geopolit", "நாடு")):
        return "map"
    if any(word in text for word in ("phone", "internet", "chip", "computer", "ai", "technology", "digital", "robot")):
        return "technology"
    if any(word in text for word in ("climate", "ocean", "water", "forest", "earth", "weather", "சுற்றுச்சூழல்")):
        return "environment"
    return "people"


def _scene_title(scene: Scene) -> str:
    value = (scene.heading or "").strip()
    return value[:46] if value else "The story behind the data"


def _hero_object(theme: str, index: int) -> str:
    variants = {
        "space": (
            "planet_and_rocket", "satellite_signal", "paired_clocks",
            "gps_triangulation", "telescope_and_galaxy", "orbit_data_chart",
            "space_station", "relativity_grid",
        ),
        "science": ("researcher_and_brain", "lab_monitor", "evidence_nodes"),
        "finance": ("animated_bar_chart", "trend_line", "comparison_bars"),
        "map": ("map_and_route", "border_map", "route_timeline"),
        "technology": ("terminal_and_signal", "network_nodes", "device_flow"),
        "family": ("father_baby_or_family", "new_chapter", "bonding_scene"),
        "environment": ("earth_and_particles", "forest_layers", "ocean_current"),
        "people": ("two_characters", "conversation", "question_card"),
    }
    options = variants.get(theme, variants["people"])
    return options[index % len(options)]


def _background(canvas: _Canvas, theme: str, index: int, local: float) -> None:
    palettes = {
        "family": ((55, 70, 104), (39, 48, 66)),
        "space": ((12, 17, 43), (40, 18, 58)),
        "science": ((218, 231, 235), (145, 170, 184)),
        "finance": ((26, 48, 61), (75, 61, 42)),
        "map": ((220, 226, 210), (166, 184, 162)),
        "technology": ((18, 28, 44), (41, 71, 83)),
        "environment": ((38, 91, 92), (16, 53, 65)),
        "people": ((65, 77, 108), (112, 72, 84)),
    }
    top, bottom = palettes.get(theme, palettes["people"])
    for y in range(0, H, 8):
        canvas.rect((0, y, W, y + 8), _mix(top, bottom, y / H))
    if theme == "space":
        for i in range(36):
            x = (i * 173 + index * 37) % W
            y = (i * 83 + index * 19) % 470
            r = 1 + (i % 3)
            canvas.ellipse((x - r, y - r, x + r, y + r), (255, 245, 206, 210))
    elif theme in {"technology", "finance"}:
        for x in range(40, W, 80):
            canvas.line(((x, 70), (x, 610)), (255, 255, 255, 22), 1)
        for y in range(100, 620, 70):
            canvas.line(((30, y), (W - 30, y)), (255, 255, 255, 22), 1)
    elif theme == "environment":
        canvas.ellipse((820, 60, 1240, 480), (90, 178, 157, 42))
        canvas.ellipse((875, 115, 1185, 425), (49, 142, 126, 230))
        canvas.polygon(((915, 210), (1000, 150), (1080, 195), (1030, 280), (930, 310)), (80, 176, 117, 220))
    elif theme in {"family", "people"}:
        canvas.rect((0, 548, W, H), (44, 37, 47, 255))
        canvas.rect((0, 540, W, 555), (105, 67, 70, 255))


def _window(canvas: _Canvas, x: int, y: int, night: bool = True) -> None:
    canvas.rect((x, y, x + 205, y + 170), (20, 31, 73) if night else (165, 214, 239), 8)
    canvas.line(((x + 102, y), (x + 102, y + 170)), (142, 88, 50), 6)
    canvas.line(((x, y + 85), (x + 205, y + 85)), (142, 88, 50), 6)
    if night:
        canvas.ellipse((x + 136, y + 20, x + 185, y + 69), (251, 239, 172))
        for i in range(10):
            px = x + 15 + (i * 43) % 174
            py = y + 12 + (i * 31) % 150
            canvas.ellipse((px, py, px + 3, py + 3), (255, 255, 255))
    else:
        canvas.ellipse((x + 143, y + 22, x + 184, y + 63), (255, 211, 98))


def _person(canvas: _Canvas, x: float, foot: float, scale: float = 1.0, shirt=(107, 130, 65),
            beard: bool = True, pose: str = "down", expression: str = "smile") -> None:
    skin = (181, 123, 85)
    hair = (28, 23, 24)
    s = scale
    # legs and torso
    canvas.line(((x - 27 * s, foot - 135 * s), (x - 27 * s, foot - 5 * s)), (44, 49, 65), int(35 * s))
    canvas.line(((x + 27 * s, foot - 135 * s), (x + 27 * s, foot - 5 * s)), (44, 49, 65), int(35 * s))
    canvas.rect((x - 62 * s, foot - 300 * s, x + 62 * s, foot - 130 * s), shirt, int(28 * s))
    if pose == "up":
        canvas.line(((x - 52 * s, foot - 270 * s), (x - 120 * s, foot - 335 * s)), shirt, int(26 * s))
        canvas.line(((x + 52 * s, foot - 270 * s), (x + 120 * s, foot - 335 * s)), shirt, int(26 * s))
        canvas.ellipse((x - 135 * s, foot - 350 * s, x - 105 * s, foot - 320 * s), skin)
        canvas.ellipse((x + 105 * s, foot - 350 * s, x + 135 * s, foot - 320 * s), skin)
    else:
        canvas.line(((x - 52 * s, foot - 270 * s), (x - 83 * s, foot - 150 * s)), shirt, int(26 * s))
        canvas.line(((x + 52 * s, foot - 270 * s), (x + 83 * s, foot - 150 * s)), shirt, int(26 * s))
        canvas.ellipse((x - 98 * s, foot - 165 * s, x - 68 * s, foot - 135 * s), skin)
        canvas.ellipse((x + 68 * s, foot - 165 * s, x + 98 * s, foot - 135 * s), skin)
    # head, hair and face
    canvas.ellipse((x - 55 * s, foot - 425 * s, x + 55 * s, foot - 305 * s), skin)
    canvas.ellipse((x - 60 * s, foot - 438 * s, x + 60 * s, foot - 350 * s), hair)
    if beard:
        canvas.rect((x - 48 * s, foot - 350 * s, x + 48 * s, foot - 315 * s), (50, 35, 30), int(15 * s))
    canvas.ellipse((x - 22 * s, foot - 378 * s, x - 13 * s, foot - 367 * s), hair)
    canvas.ellipse((x + 13 * s, foot - 378 * s, x + 22 * s, foot - 367 * s), hair)
    mouth_y = foot - 342 * s
    if expression == "o":
        canvas.ellipse((x - 8 * s, mouth_y - 6 * s, x + 8 * s, mouth_y + 9 * s), (110, 40, 40))
    else:
        canvas.line(((x - 13 * s, mouth_y), (x + 13 * s, mouth_y)), (110, 40, 40), int(4 * s))


def _baby(canvas: _Canvas, x: float, y: float, scale: float = 1.0) -> None:
    s = scale
    canvas.ellipse((x - 65 * s, y - 25 * s, x + 70 * s, y + 52 * s), (252, 211, 73))
    canvas.ellipse((x - 75 * s, y - 55 * s, x - 10 * s, y + 20 * s), (199, 144, 105))
    canvas.arc((x - 68 * s, y - 64 * s, x - 15 * s, y - 20 * s), 180, 355, fill=(45, 30, 28), width=max(2, int(5 * s)))
    canvas.ellipse((x - 46 * s, y - 32 * s, x - 40 * s, y - 26 * s), (140, 52, 60))


def _cradle(canvas: _Canvas, x: float, y: float, scale: float = 1.0) -> None:
    s = scale
    wood = (137, 86, 49)
    canvas.line(((x - 100 * s, y - 125 * s), (x - 115 * s, y)), wood, int(10 * s))
    canvas.line(((x + 100 * s, y - 125 * s), (x + 115 * s, y)), wood, int(10 * s))
    canvas.line(((x - 103 * s, y - 125 * s), (x + 103 * s, y - 125 * s)), wood, int(10 * s))
    canvas.line(((x - 65 * s, y - 120 * s), (x - 65 * s, y - 52 * s)), (202, 186, 155), int(3 * s))
    canvas.line(((x + 65 * s, y - 120 * s), (x + 65 * s, y - 52 * s)), (202, 186, 155), int(3 * s))
    canvas.ellipse((x - 80 * s, y - 110 * s, x + 80 * s, y - 8 * s), wood)


def _heart(canvas: _Canvas, x: float, y: float, size: float, alpha: int = 230) -> None:
    c = (236, 77, 111, max(0, min(255, alpha)))
    canvas.ellipse((x - size, y - size, x, y), c)
    canvas.ellipse((x, y - size, x + size, y), c)
    canvas.polygon(((x - size, y - size / 3), (x + size, y - size / 3), (x, y + size * 1.35)), c)


def _family_scene(canvas: _Canvas, index: int, local: float, duration: float) -> None:
    phase = min(3, int(local / max(2.5, duration / 4)))
    variant = index % 8
    # The reference episode uses a different composition for each beat.  Keep
    # the reusable family palette, but swap the visual grammar by scene index
    # instead of repeating one bedroom card 24 times.
    if variant == 2:
        canvas.rect((180, 120, 1100, 580), (244, 232, 216), 24)
        _person(canvas, 470 + math.sin(local) * 4, 680, .92, (196, 76, 82), beard=False)
        _person(canvas, 790 + math.sin(local * .8) * 4, 680, .92, (106, 130, 63), beard=True)
        canvas.rect((550, 245, 730, 380), (250, 250, 248), 12, outline=(152, 100, 80), width=4)
        canvas.text(640, 285, "NEW CHAPTER", 20, (160, 50, 60), bold=True)
        canvas.line(((590, 335), (690, 335)), (160, 50, 60), 4)
        _heart(canvas, 640, 430 + math.sin(local * 3) * 8, 18, 220)
        return
    if variant == 3:
        canvas.rect((80, 100, 1200, 580), (221, 229, 232), 20)
        canvas.rect((860, 150, 1130, 420), (29, 61, 70), 12)
        canvas.rect((885, 185, 1105, 268), (235, 244, 244), 8)
        canvas.text(995, 227, "LABOUR ROOM", 20, (151, 41, 50), bold=True)
        canvas.ellipse((210, 105, 345, 240), (250, 250, 250), outline=(60, 60, 60), width=6)
        canvas.line(((277, 172), (277, 125)), (40, 40, 40), 5)
        canvas.line(((277, 172), (325, 188)), (40, 40, 40), 5)
        canvas.line(((110, 470), (430, 470)), (205, 50, 67), 4)
        _person(canvas, 600 + math.sin(local * 1.5) * 6, 680, 1.12, (106, 130, 63), beard=True, expression="o")
        return
    if variant == 4:
        canvas.rect((80, 95, 1190, 590), (24, 35, 56), 18)
        _person(canvas, 435, 680, 1.12, (106, 130, 63), beard=True)
        _baby(canvas, 630, 430 + math.sin(local * 2.3) * 5, 1.5)
        canvas.ellipse((875, 240, 1110, 470), (239, 132, 158, 230))
        for i in range(9):
            a = local * .9 + i * .7
            x = 990 + math.cos(a) * (65 + (i % 3) * 23)
            y = 355 + math.sin(a) * (52 + (i % 2) * 18)
            canvas.ellipse((x - 7, y - 7, x + 7, y + 7), (255, 226, 126, 245))
        canvas.text(990, 515, "BONDING HORMONE", 22, (255, 255, 255), bold=True)
        return
    if variant == 5:
        canvas.rect((0, 560, W, H), (38, 44, 54, 255))
        _person(canvas, 270, 680, 1.02, (88, 122, 145), beard=True, expression="flat")
        canvas.ellipse((850, 210, 1110, 455), (229, 132, 158, 235))
        nodes = [(905, 280), (985, 250), (1045, 330), (950, 380), (860, 370), (1030, 420)]
        for i, (x, y) in enumerate(nodes):
            nx, ny = nodes[(i + 1) % len(nodes)]
            canvas.line(((x, y), (nx, ny)), (122, 214, 235, 180), 4)
            canvas.ellipse((x - 10, y - 10, x + 10, y + 10), (255, 226, 126))
        canvas.text(975, 515, "BRAIN ADAPTS", 25, (255, 255, 255), bold=True)
        return
    if variant == 6:
        canvas.rect((120, 110, 1160, 600), (35, 43, 52), 20)
        _person(canvas, 450 + math.sin(local) * 4, 680, 1.12, (106, 130, 63), beard=True, expression="flat")
        canvas.rect((745, 200, 1060, 390), (16, 25, 38), 18, outline=(105, 208, 190), width=4)
        canvas.line(((780, 320), (830, 320), (850, 280), (885, 370), (920, 250), (960, 320), (1030, 320)), (89, 231, 173), 5)
        canvas.text(902, 430, "STRESS / RECOVERY", 22, (255, 198, 74), bold=True)
        canvas.ellipse((205, 165, 330, 290), (245, 245, 245), outline=(65, 65, 65), width=5)
        canvas.line(((267, 228), (267, 190)), (55, 55, 55), 4)
        canvas.line(((267, 228), (302, 242)), (55, 55, 55), 4)
        return
    if variant == 7:
        canvas.rect((70, 95, 1210, 590), (232, 210, 179), 22)
        _person(canvas, 430 + math.sin(local) * 3, 680, .98, (106, 130, 63), beard=True)
        _person(canvas, 780 + math.sin(local * .8) * 3, 680, .95, (196, 76, 82), beard=False)
        _baby(canvas, 605, 430 + math.sin(local * 2.4) * 4, 1.15)
        canvas.rect((245, 470, 385, 548), (248, 248, 247), 10)
        canvas.text(315, 510, "CALL", 20, (45, 65, 80), bold=True)
        for i in range(5):
            q = (local * .18 + i / 5) % 1
            _heart(canvas, 540 + i * 130, 480 - q * 340, 10, int(220 * math.sin(math.pi * q)))
        return
    _window(canvas, 70, 80, night=phase < 2)
    canvas.ellipse((1020, 160, 1220, 360), (255, 199, 99, 40))
    canvas.rect((1058, 260, 1180, 330), (255, 196, 95), 12)
    canvas.line(((1120, 330), (1120, 540)), (130, 82, 48), 8)
    if phase == 0:
        canvas.rect((105, 450, 460, 610), (124, 74, 93), 30)
        canvas.rect((230, 425, 480, 545), (160, 94, 113), 30)
        _person(canvas, 270 + math.sin(local * 1.7) * 4, 650, 0.75, (115, 75, 96), beard=False, expression="o")
        _cradle(canvas, 940, 635, 1.05)
    elif phase == 1:
        _person(canvas, 645 + math.sin(local * 1.3) * 7, 670, 1.10, (106, 130, 63), beard=True, pose="down")
        _baby(canvas, 650, 445 + math.sin(local * 2.2) * 5, 0.92)
        _cradle(canvas, 920, 635, 1.0)
    elif phase == 2:
        _person(canvas, 640, 675, 1.22, (106, 130, 63), beard=True, pose="up", expression="o")
        canvas.ellipse((850, 170, 1080, 390), (235, 126, 157, 235))
        for i in range(10):
            a = local * 1.2 + i * math.pi / 5
            x = 965 + math.cos(a) * (70 + (i % 3) * 24)
            y = 280 + math.sin(a) * (55 + (i % 2) * 22)
            canvas.ellipse((x - 8, y - 8, x + 8, y + 8), (255, 227, 127, 240))
        canvas.text(965, 430, "bonding + care", 22, (255, 255, 255), bold=True)
    else:
        _person(canvas, 470 + math.sin(local) * 3, 680, 1.0, (106, 130, 63), beard=True)
        _person(canvas, 760 + math.sin(local * .8) * 3, 680, .95, (196, 76, 82), beard=False)
        _baby(canvas, 620, 450 + math.sin(local * 2.2) * 4, 1.1)
        for i in range(5):
            q = (local * .18 + i / 5) % 1
            _heart(canvas, 560 + i * 115, 500 - q * 360, 10 + (i % 2) * 3, int(220 * math.sin(math.pi * q)))
    canvas.rect((355, 116, 540, 183), (9, 12, 20, 190), 14)
    canvas.text(448, 150, "2:00 AM" if phase == 0 else "new chapter", 27, (255, 115, 120), bold=True)


def _space_scene(canvas: _Canvas, index: int, local: float, duration: float) -> None:
    variant = index % 8
    progress = (local / max(.1, duration))

    # Space stories often contain several consecutive scenes.  Keep the
    # palette coherent, but change the visual grammar so each beat has a
    # different hero object instead of repeating one rocket card.
    if variant == 1:
        canvas.rect((80, 90, 1200, 600), (13, 24, 48, 255), 22)
        earth_x, earth_y = 330, 430
        canvas.ellipse((earth_x - 150, earth_y - 150, earth_x + 150, earth_y + 150), (62, 104, 184, 255))
        canvas.ellipse((earth_x - 112, earth_y - 120, earth_x + 118, earth_y + 120), (57, 143, 103, 180))
        sat_x = 820 + math.sin(local * .7) * 45
        sat_y = 260 + math.cos(local * .6) * 30
        canvas.rect((sat_x - 38, sat_y - 30, sat_x + 38, sat_y + 30), (224, 228, 232), 8)
        canvas.rect((sat_x - 190, sat_y - 18, sat_x - 50, sat_y + 18), (70, 145, 204), 4)
        canvas.rect((sat_x + 50, sat_y - 18, sat_x + 190, sat_y + 18), (70, 145, 204), 4)
        canvas.line(((sat_x, sat_y + 30), (sat_x, sat_y + 105)), (242, 180, 76), 5)
        for i in range(5):
            y = 170 + i * 48
            canvas.line(((560, y), (sat_x - 55, sat_y + (i - 2) * 19)), (255, 204, 95, 190), 3)
        canvas.text(92, 88, "SATELLITE SIGNAL", 25, (255, 198, 71), bold=True, anchor="la")
        canvas.text(95, 132, "clock sync keeps the map alive", 23, (240, 240, 240), anchor="la")
        return
    if variant == 2:
        canvas.rect((100, 110, 1180, 600), (19, 28, 57, 255), 24)
        canvas.ellipse((640, 290, 900, 550), (62, 104, 184, 255))
        canvas.ellipse((674, 320, 875, 520), (57, 143, 103, 180))
        for x, label, speed, color in ((300, "GROUND CLOCK", "steady", (83, 209, 185)), (1000, "ORBIT CLOCK", "fast", (245, 160, 78))):
            canvas.ellipse((x - 105, 210, x + 105, 420), (236, 238, 229), outline=color, width=8)
            canvas.ellipse((x - 8, 307, x + 8, 323), color)
            angle = local * (1.0 if x < 500 else 1.7)
            canvas.line(((x, 315), (x + math.cos(angle) * 62, 315 + math.sin(angle) * 62)), (42, 48, 62), 6)
            canvas.line(((x, 315), (x + math.cos(angle * .13) * 82, 315 + math.sin(angle * .13) * 82)), (42, 48, 62), 4)
            canvas.text(x, 458, label, 19, color, bold=True)
            canvas.text(x, 490, speed, 18, (245, 245, 245))
        canvas.line(((405, 315), (595, 315)), (255, 204, 95), 4)
        canvas.line(((945, 315), (755, 315)), (255, 204, 95), 4)
        canvas.text(640, 150, "TIME DILATION", 27, (255, 198, 71), bold=True)
        return
    if variant == 3:
        canvas.rect((90, 95, 1190, 610), (226, 229, 214), 22)
        for x in range(170, 1180, 90):
            canvas.line(((x, 150), (x, 645)), (102, 139, 129, 90), 2)
        for y in range(160, 650, 70):
            canvas.line(((140, y), (1210, y)), (102, 139, 129, 90), 2)
        phone_x, phone_y = 680, 470 + math.sin(local * 1.3) * 15
        canvas.rect((phone_x - 42, phone_y - 75, phone_x + 42, phone_y + 75), (37, 49, 67), 10)
        canvas.rect((phone_x - 30, phone_y - 54, phone_x + 30, phone_y + 50), (88, 197, 211), 5)
        canvas.ellipse((phone_x - 9, phone_y + 56, phone_x + 9, phone_y + 74), (248, 198, 83))
        satellites = [(280, 220), (1030, 220), (1010, 570)]
        for sx, sy in satellites:
            canvas.ellipse((sx - 24, sy - 24, sx + 24, sy + 24), (240, 242, 245), outline=(236, 105, 72), width=5)
            canvas.line(((sx - 42, sy), (sx + 42, sy)), (70, 145, 204), 7)
            canvas.line(((sx, sy - 42), (sx, sy + 42)), (70, 145, 204), 7)
            canvas.line(((sx, sy), (phone_x, phone_y)), (194, 63, 73, 200), 4)
        canvas.text(135, 130, "THREE SIGNALS", 27, (52, 83, 80), bold=True, anchor="la")
        canvas.text(140, 170, "triangulation finds the position", 22, (52, 83, 80), anchor="la")
        return
    if variant == 4:
        canvas.rect((100, 100, 1180, 610), (20, 17, 42), 22)
        cx, cy = 810, 370
        for radius, color, width in ((220, (235, 117, 177, 150), 8), (150, (115, 177, 238, 180), 6), (88, (248, 204, 100, 210), 4)):
            canvas.arc((cx - radius, cy - radius * .62, cx + radius, cy + radius * .62), 18, 345, fill=color, width=width)
        canvas.ellipse((cx - 36, cy - 36, cx + 36, cy + 36), (255, 197, 83))
        canvas.line(((220, 500), (355, 350)), (225, 230, 215), 14)
        canvas.line(((355, 350), (500, 500)), (225, 230, 215), 14)
        canvas.ellipse((325, 325, 385, 385), (52, 54, 67), outline=(245, 196, 82), width=5)
        canvas.line(((355, 385), (355, 560)), (52, 54, 67), 9)
        canvas.text(135, 145, "LOOKING DEEPER", 27, (255, 198, 71), bold=True, anchor="la")
        canvas.text(135, 188, "a telescope turns light into evidence", 22, (240, 240, 240), anchor="la")
        return
    if variant == 5:
        canvas.rect((100, 100, 1180, 610), (20, 27, 50), 22)
        canvas.text(145, 145, "ORBIT DATA", 27, (255, 198, 71), bold=True, anchor="la")
        points = []
        for i in range(9):
            x = 180 + i * 105
            y = 470 - i * 25 - math.sin(local * 1.2 + i * .8) * 45
            points.append((x, y))
        canvas.line(points, (89, 225, 193), 6)
        for i, (x, y) in enumerate(points):
            canvas.ellipse((x - 10, y - 10, x + 10, y + 10), (248, 195, 82))
            canvas.text(x, y + 35, str(i + 1), 17, (230, 230, 230))
        canvas.line(((180, 525), (1080, 525)), (228, 232, 235), 3)
        canvas.line(((180, 210), (180, 525)), (228, 232, 235), 3)
        canvas.text(180, 560, "seconds", 18, (228, 232, 235), anchor="la")
        canvas.text(142, 245, "clock correction", 20, (89, 225, 193), anchor="la")
        return
    if variant == 6:
        canvas.rect((95, 95, 1185, 610), (17, 25, 49), 24)
        canvas.text(140, 140, "ORBITAL HOME", 27, (255, 198, 71), bold=True, anchor="la")
        canvas.text(142, 180, "a machine built for the long view", 22, (235, 240, 245), anchor="la")
        cx, cy = 700, 390
        canvas.ellipse((cx - 95, cy - 95, cx + 95, cy + 95), (68, 83, 116), outline=(240, 200, 91), width=6)
        for i in range(6):
            angle = local * .25 + i * math.pi / 3
            x = cx + math.cos(angle) * 150
            y = cy + math.sin(angle) * 105
            canvas.line(((cx + math.cos(angle) * 95, cy + math.sin(angle) * 95), (x, y)), (104, 207, 218), 5)
            canvas.rect((x - 37, y - 25, x + 37, y + 25), (226, 230, 235), 7)
        canvas.ellipse((280, 345, 380, 445), (62, 104, 184, 255))
        canvas.ellipse((302, 362, 377, 433), (57, 143, 103, 180))
        canvas.arc((220, 315, 440, 475), 190, 345, fill=(250, 215, 123), width=4)
        return
    if variant == 7:
        canvas.rect((95, 100, 1185, 610), (21, 23, 47), 24)
        canvas.text(140, 145, "RELATIVITY FIELD", 27, (255, 198, 71), bold=True, anchor="la")
        canvas.text(142, 185, "mass bends the clock's path", 22, (235, 240, 245), anchor="la")
        for y in range(250, 610, 55):
            points = []
            for x in range(150, 1170, 35):
                bend = 92 * math.exp(-((x - 700) / 220) ** 2) * math.sin((y - 250) / 105 + local * .6)
                points.append((x, y + bend))
            canvas.line(points, (85, 170, 195, 150), 2)
        for x in range(150, 1170, 70):
            points = []
            for y in range(220, 620, 28):
                bend = 72 * math.exp(-((y - 420) / 170) ** 2) * math.sin((x - 150) / 145 + local * .5)
                points.append((x + bend, y))
            canvas.line(points, (235, 132, 185, 125), 2)
        canvas.ellipse((620, 340, 780, 500), (248, 198, 82, 230))
        canvas.ellipse((650, 370, 750, 470), (24, 27, 47))
        return

    cx, cy = 680 + math.sin(local * .7) * 35, 370 + math.sin(local * .4) * 18
    canvas.ellipse((cx - 130, cy - 130, cx + 130, cy + 130), (67, 108, 190, 255))
    canvas.ellipse((cx - 95, cy - 102, cx + 120, cy + 112), (57, 143, 103, 180))
    canvas.arc((cx - 180, cy - 60, cx + 180, cy + 100), 200, 335, fill=(250, 215, 123), width=4)
    rx = 140 + progress * 580
    ry = 460 - progress * 270
    canvas.polygon(((rx, ry), (rx - 54, ry + 82), (rx + 54, ry + 82)), (232, 235, 240))
    canvas.polygon(((rx - 54, ry + 82), (rx - 98, ry + 112), (rx - 66, ry + 42)), (241, 132, 74))
    canvas.polygon(((rx + 54, ry + 82), (rx + 98, ry + 112), (rx + 66, ry + 42)), (241, 132, 74))
    canvas.line(((rx, ry - 45), (rx - progress * 440, ry + progress * 200)), (255, 203, 91), 5)
    canvas.text(92, 88, "MISSION TIMELINE", 25, (255, 198, 71), bold=True, anchor="la")
    canvas.text(95, 132, "from question to orbit", 23, (240, 240, 240), anchor="la")


def _science_scene(canvas: _Canvas, index: int, local: float, duration: float) -> None:
    canvas.rect((0, 545, W, H), (104, 126, 136, 255))
    canvas.rect((820, 90, 1190, 420), (29, 59, 80, 245), 15)
    canvas.rect((855, 125, 1155, 230), (222, 239, 244), 8)
    canvas.text(1005, 177, "RESEARCH", 29, (140, 44, 56), bold=True)
    _person(canvas, 545 + math.sin(local * 1.1) * 5, 690, 1.05, (75, 126, 143), beard=True, expression="o")
    cx, cy = 850, 380
    canvas.ellipse((cx - 165, cy - 110, cx + 165, cy + 110), (229, 135, 157, 235))
    for i in range(15):
        a = local * (0.8 + i * .01) + i * .42
        x = cx + math.cos(a) * (65 + (i % 4) * 28)
        y = cy + math.sin(a) * (42 + (i % 3) * 25)
        canvas.ellipse((x - 7, y - 7, x + 7, y + 7), (255, 224, 120, 245))
        if i:
            canvas.line(((x, y), (cx + math.cos(a - .42) * (65 + ((i - 1) % 4) * 28), cy + math.sin(a - .42) * (42 + ((i - 1) % 3) * 25))), (122, 215, 236, 180), 3)
    canvas.text(850, 535, "evidence changes the story", 23, (255, 255, 255), bold=True)


def _finance_scene(canvas: _Canvas, index: int, local: float, duration: float) -> None:
    canvas.text(76, 82, "WHAT THE NUMBERS SHOW", 25, (255, 197, 73), bold=True, anchor="la")
    baseline = 565
    values = [150, 245, 210, 360, 315, 475]
    for i, value in enumerate(values):
        height = value * min(1.0, local / 1.2) * (0.92 + .08 * math.sin(local + i))
        x = 170 + i * 145
        canvas.rect((x, baseline - height, x + 78, baseline), (218, 165 if i % 2 else 104, 64), 10)
        canvas.text(x + 39, baseline + 28, str(2020 + i), 18, (235, 235, 235))
    canvas.line(((120, baseline), (1110, baseline)), (245, 245, 245), 4)
    canvas.ellipse((880, 140, 1100, 360), (255, 205, 83, 80))
    canvas.text(990, 250, "↑", 112, (255, 218, 102), bold=True)


def _map_scene(canvas: _Canvas, index: int, local: float, duration: float) -> None:
    canvas.rect((90, 90, 1170, 585), (221, 229, 211, 220), 24)
    regions = [((180, 190), (430, 145), (137, 181, 150)), ((470, 180), (690, 280), (190, 173, 119)), ((770, 160), (1080, 260), (139, 171, 193)), ((310, 390), (710, 540), (195, 144, 123))]
    for (x0, y0), (x1, y1), color in regions:
        canvas.ellipse((x0, y0, x1, y1), color)
    start = (250, 480)
    end = (1015, 210)
    p = min(1, max(0, local / max(.1, duration)))
    current = (start[0] + (end[0] - start[0]) * p, start[1] + (end[1] - start[1]) * p)
    canvas.line((start, current), (184, 63, 73), 9)
    canvas.ellipse((current[0] - 12, current[1] - 12, current[0] + 12, current[1] + 12), (184, 63, 73))
    canvas.text(150, 132, "THE MAP EXPLAINS IT", 25, (47, 74, 76), bold=True, anchor="la")


def _technology_scene(canvas: _Canvas, index: int, local: float, duration: float) -> None:
    canvas.rect((140, 150, 560, 510), (35, 45, 62), 25, outline=(89, 207, 202), width=4)
    canvas.rect((180, 190, 520, 390), (12, 20, 35), 15)
    for i, line in enumerate(("> signal received", "> model compares", "> answer changes")):
        canvas.text(205, 235 + i * 58, line, 23, (96, 227, 181), anchor="la")
    canvas.ellipse((870, 290, 1020, 440), (67, 191, 206, 150))
    canvas.ellipse((910, 330, 980, 400), (255, 198, 92, 240))
    for i in range(7):
        y = 235 + i * 38
        canvas.line(((680, y), (840, y + math.sin(local * 2 + i) * 12)), (90, 206, 225, 190), 4)
        canvas.ellipse((670, y - 5, 680, y + 5), (255, 198, 92))
    canvas.text(92, 82, "A SYSTEM IN MOTION", 25, (255, 198, 74), bold=True, anchor="la")


def _people_scene(canvas: _Canvas, index: int, local: float, duration: float) -> None:
    _person(canvas, 420 + math.sin(local) * 8, 685, 1.05, (87, 117, 157), beard=False, pose="up")
    _person(canvas, 810 + math.sin(local * .8) * 8, 685, 1.05, (185, 104, 80), beard=True, expression="o")
    canvas.ellipse((640, 270, 770, 400), (255, 198, 83, 210))
    canvas.text(705, 335, "?", 80, (59, 50, 60), bold=True)


def _draw_scene(scene: Scene, index: int, local: float, duration: float) -> Image.Image:
    theme = _theme(scene)
    canvas = _Canvas((40, 45, 60))
    _background(canvas, theme, index, local)
    renderers = {
        "family": _family_scene,
        "space": _space_scene,
        "science": _science_scene,
        "finance": _finance_scene,
        "map": _map_scene,
        "technology": _technology_scene,
        "environment": _space_scene,
        "people": _people_scene,
    }
    renderers.get(theme, _people_scene)(canvas, index, local, duration)
    return canvas.image


def _caption_layer(caption: str) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if not caption:
        return layer
    draw = ImageDraw.Draw(layer, "RGBA")
    # Keep captions readable and close to the reference's two-line treatment.
    words = caption.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) > 64 and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    lines = lines[-3:]
    font = _font(29, True)
    line_height = 40
    top = H - 22 - line_height * len(lines) - 18
    draw.rounded_rectangle((60, top, W - 60, H - 16), radius=16, fill=(0, 0, 0, 190))
    for i, line in enumerate(lines):
        draw.text((W // 2, top + 20 + i * line_height), line, font=font, fill=(255, 255, 255, 255), anchor="mm")
    return layer


class CartoonDocumentaryRenderer:
    """Render a source-backed episode as animated flat 2D documentary scenes."""

    def __init__(self, ffmpeg: str = "ffmpeg", render_fps: int = FPS):
        self.ffmpeg = shutil.which(ffmpeg) or ffmpeg
        self.render_fps = max(6, min(24, int(render_fps)))
        self.renderer_class = self.__class__.__name__

    def render(self, scenes: list[Scene], audio_path: Path, subtitle_path: Path, output: Path,
               work_dir: Path, category: str, *, job_id: str | None = None) -> None:
        if not scenes or not audio_path.is_file() or not subtitle_path.is_file():
            raise RuntimeError("Cartoon documentary renderer requires scenes, narration audio, and subtitles")
        captions = read_srt(subtitle_path)
        duration = max(scene.end for scene in scenes)
        root = work_dir / "cartoon-documentary"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        diagnostics = []
        for index, scene in enumerate(scenes, start=1):
            theme = _theme(scene)
            diagnostics.append({
                "scene_id": index,
                "narration": scene.narration,
                "semantic_subject": theme,
                "resolved_asset": "procedural_2d_scene_graph",
                "background": theme,
                "hero_object": _hero_object(theme, index - 1),
                "animation_events": ["camera_push", "phase_change_every_4s", "object_motion", "caption_sync", "crossfade_transition"],
                "renderer_class": self.renderer_class,
                "renderer_function": "CartoonDocumentaryRenderer._draw_scene -> Pillow primitives -> FFmpeg",
                "fallback_used": False,
                "fallback_reason": None,
                "theme": theme,
            })
        (root / "runtime-diagnostics.json").write_text(json.dumps({
            "video_render_style": "cartoon_documentary",
            "renderer_class": self.renderer_class,
            "planner_invoked": False,
            "semantic_scene_router": "cartoon_documentary._theme",
            "scenes": diagnostics,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (root / "runtime-diagnostics.json").chmod(0o600)
        frame_dir = Path(tempfile.mkdtemp(prefix="mysterymind-cartoon-"))
        try:
            total = max(1, int(math.ceil(duration * self.render_fps)))
            scene_index = 0
            for frame_index in range(total):
                clock = frame_index / self.render_fps
                while scene_index + 1 < len(scenes) and clock >= scenes[scene_index].end:
                    scene_index += 1
                scene = scenes[scene_index]
                scene_duration = max(0.1, scene.end - scene.start)
                local = max(0.0, clock - scene.start)
                image = _draw_scene(scene, scene_index, local, scene_duration)
                # A gentle camera push is applied to the whole composition, so
                # the scene never feels like a frozen card.
                progress = max(0.0, min(1.0, local / scene_duration))
                zoom = 1.0 + 0.045 * (progress if scene_index % 2 == 0 else 1.0 - progress)
                crop_w, crop_h = int(W / zoom), int(H / zoom)
                crop_x = int((W - crop_w) * (0.5 + 0.08 * math.sin(local * .35)))
                crop_y = int((H - crop_h) * (0.45 + 0.08 * math.cos(local * .3)))
                image = image.crop((max(0, crop_x), max(0, crop_y), min(W, crop_x + crop_w), min(H, crop_y + crop_h))).resize((W, H), Image.Resampling.LANCZOS)
                caption = next((cue.text for cue in captions if cue.start <= clock < cue.end), "")
                image.alpha_composite(_caption_layer(caption))
                fade = min(1.0, local / TRANSITION, (scene.end - clock) / TRANSITION)
                if fade < 1.0:
                    image = Image.blend(Image.new("RGBA", (W, H), (4, 7, 12, 255)), image, max(0.0, fade))
                image.convert("RGB").save(frame_dir / f"frame_{frame_index:06d}.jpg", quality=92, subsampling=0)

            silent = root / "visuals-only.mp4"
            encode = subprocess.run([
                self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-framerate", str(self.render_fps), "-i", str(frame_dir / "frame_%06d.jpg"),
                "-vf", "fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(silent),
            ], capture_output=True, text=True, timeout=3600, check=False)
            if encode.returncode:
                raise RuntimeError(f"Cartoon frame encoding failed: {encode.stderr[-2000:]}")
            output.parent.mkdir(parents=True, exist_ok=True)
            mux = subprocess.run([
                self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(silent),
                "-i", str(audio_path), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(output),
            ], capture_output=True, text=True, timeout=1800, check=False)
            if mux.returncode:
                raise RuntimeError(f"Cartoon audio mux failed: {mux.stderr[-2000:]}")
        finally:
            shutil.rmtree(frame_dir, ignore_errors=True)

