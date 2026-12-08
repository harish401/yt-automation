from __future__ import annotations

import html
import math
from dataclasses import dataclass

import svgwrite


@dataclass(frozen=True)
class Theme:
    background: str
    background2: str
    ink: str
    paper: str
    accent: str
    secondary: str
    glow: str


THEMES = {
    "science": Theme("#071C31", "#073F4A", "#F5F0DF", "#F8F4E8", "#FFC857", "#32D5D2", "#FF6B4A"),
    "history": Theme("#2A1712", "#7A4931", "#FFF1D3", "#F4D6A5", "#E5A94C", "#D66A4A", "#9E382D"),
    "mystery": Theme("#100F2C", "#3D1D58", "#F5F0DF", "#F8F4E8", "#E8A34E", "#B66DFF", "#E95757"),
    "business": Theme("#0B1729", "#233C60", "#F7F1DF", "#F8F4E8", "#E6B84D", "#7CB8C8", "#D85C4A"),
    "ai": Theme("#061F24", "#075C63", "#F5F0DF", "#F8F4E8", "#7EF2D0", "#42B8FF", "#A875FF"),
}


def theme_for(category: str, kind: str = "") -> Theme:
    value = f"{category} {kind}".lower()
    if any(word in value for word in ("history", "culture", "war")):
        return THEMES["history"]
    if any(word in value for word in ("mystery", "unknown")):
        return THEMES["mystery"]
    if any(word in value for word in ("business", "econom", "finance", "market")):
        return THEMES["business"]
    if any(word in value for word in ("ai", "technology", "tech")):
        return THEMES["ai"]
    return THEMES["science"]


def _safe(value: str) -> str:
    return html.escape(" ".join(str(value).split())[:180])


def _path_points(points: list[tuple[float, float]]) -> str:
    if not points:
        return ""
    head = f"M {points[0][0]:.1f},{points[0][1]:.1f}"
    return head + " ".join(f"L {x:.1f},{y:.1f}" for x, y in points[1:])


def build_svg_frame(*, kind: str, title: str, voice_text: str, caption: str, category: str,
                    progress: float, clock: float, width: int = 1920, height: int = 1080) -> str:
    """Build one animated SVG frame; objects are independently drawn and moved."""
    theme = theme_for(category, kind)
    drawing = svgwrite.Drawing(size=(width, height), profile="full")
    defs = drawing.defs
    gradient_id = "bg"
    defs.add(drawing.linearGradient(id=gradient_id, start=(0, 0), end=(1, 1), gradientUnits="objectBoundingBox"))
    gradient = defs.elements[-1]
    gradient.add_stop_color(0, theme.background)
    gradient.add_stop_color(1, theme.background2)
    drawing.add(drawing.rect(insert=(0, 0), size=(width, height), fill=f"url(#{gradient_id})"))

    # Camera drift gives every beat a small documentary push rather than a static card.
    zoom = 1.0 + 0.025 * math.sin(clock * 0.55)
    pan_x = 12 * math.sin(clock * 0.31)
    canvas = drawing.g(transform=f"translate({pan_x:.2f},0) scale({zoom:.5f})")
    canvas.add(drawing.text("MYSTERYMIND  /  2D DOCUMENTARY", insert=(86, 60), fill=theme.paper, font_size=19, font_weight="bold", opacity=0.72))
    canvas.add(drawing.text(kind.replace("_", " ").upper(), insert=(width - 90, 60), fill=theme.accent, font_size=18, text_anchor="end", font_weight="bold"))
    canvas.add(drawing.text(_safe(title), insert=(100, 170), fill=theme.paper, font_size=56, font_weight="bold"))
    canvas.add(drawing.line(start=(100, 205), end=(760, 205), stroke=theme.accent, stroke_width=6, opacity=0.85))

    if kind in {"flow", "map"}:
        for lane, colour in enumerate((theme.secondary, theme.accent)):
            points = [(180 + i * 20, 480 + lane * 170 + math.sin(i * 0.22 + clock * (2 if lane == 0 else -1.4)) * 42) for i in range(76)]
            canvas.add(drawing.path(d=_path_points(points), fill="none", stroke=colour, stroke_width=13, stroke_linecap="round"))
            dot = points[int((clock * (10 + lane * 4)) % len(points))]
            canvas.add(drawing.circle(center=dot, r=18, fill=theme.paper))
        canvas.add(drawing.text("animated route", insert=(1400, 850), fill=theme.paper, font_size=25, font_weight="bold"))
    elif kind == "lightning":
        canvas.add(drawing.rect(insert=(170, 300), size=(1580, 560), rx=30, fill="#111A3C", opacity=0.8))
        bolt = [(960, 355), (895, 520), (980, 520), (850, 770), (930, 610), (865, 610)]
        canvas.add(drawing.polyline(points=bolt, fill="none", stroke=theme.accent, stroke_width=22, stroke_linejoin="round", opacity=0.75 + 0.25 * math.sin(clock * 18)))
        canvas.add(drawing.polyline(points=bolt, fill="none", stroke=theme.paper, stroke_width=7, stroke_linejoin="round"))
        for branch in range(4):
            canvas.add(drawing.line(start=(960, 520), end=(650 + branch * 200, 710 + branch * 15), stroke=theme.secondary, stroke_width=5, opacity=0.85))
    elif kind == "thermal":
        reveal = max(0.0, min(1.0, progress * 1.2))
        for ring in range(6):
            radius = (90 + ring * 70) * reveal
            canvas.add(drawing.circle(center=(960, 570), r=radius, fill="none", stroke=theme.glow, stroke_width=6, opacity=0.78 - ring * 0.08))
        canvas.add(drawing.line(start=(960, 330), end=(960, 820), stroke=theme.accent, stroke_width=26))
        canvas.add(drawing.text("30,000 K", insert=(1160, 570), fill=theme.accent, font_size=64, font_weight="bold"))
    elif kind in {"sun_compare", "comparison"}:
        for x, label, colour, radius in ((620, "SUN", theme.glow, 165), (1320, "LIGHTNING", theme.accent, 88)):
            canvas.add(drawing.circle(center=(x, 580), r=radius * max(0.05, progress), fill=colour, opacity=0.92))
            canvas.add(drawing.text(label, insert=(x, 830), fill=theme.paper, font_size=27, text_anchor="middle", font_weight="bold"))
        canvas.add(drawing.line(start=(330, 910), end=(1600, 910), stroke=theme.paper, stroke_width=4, opacity=0.35))
        canvas.add(drawing.line(start=(620, 910), end=(1320, 910), stroke=theme.glow, stroke_width=12))
    elif kind in {"shockwave", "sinking"}:
        for ring in range(5):
            phase = (progress + ring * 0.14) % 1.0
            canvas.add(drawing.circle(center=(960, 570), r=110 + phase * 460, fill="none", stroke=theme.accent, stroke_width=7, opacity=1 - phase))
        canvas.add(drawing.circle(center=(960, 570), r=38, fill=theme.paper))
        canvas.add(drawing.text("THUNDER" if kind == "shockwave" else "DENSE WATER", insert=(960, 850), fill=theme.accent, font_size=31, text_anchor="middle", font_weight="bold"))
    elif kind in {"metric", "temperature"}:
        for index in range(12):
            x = 220 + index * 125
            h = (130 + index * 22) * max(0.1, min(1.0, progress * 1.2))
            canvas.add(drawing.rect(insert=(x, 800 - h), size=(72, h), rx=12, fill=theme.secondary if index < 6 else theme.glow, opacity=0.95))
    else:
        canvas.add(drawing.circle(center=(1450, 540), r=155, fill=theme.secondary, opacity=0.35))
        canvas.add(drawing.text("✓", insert=(1450, 600), fill=theme.accent, font_size=190, text_anchor="middle", font_weight="bold"))

    if caption:
        canvas.add(drawing.rect(insert=(300, 930), size=(1320, 74), rx=14, fill="#05070C", opacity=0.91))
        canvas.add(drawing.line(start=(338, 946), end=(338, 990), stroke=theme.accent, stroke_width=6))
        canvas.add(drawing.text(_safe(caption), insert=(960, 978), fill=theme.paper, font_size=25, text_anchor="middle", font_weight="bold"))
    drawing.add(canvas)
    return drawing.tostring()
