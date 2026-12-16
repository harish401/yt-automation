from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Sequence

from .models import Scene


@dataclass(frozen=True)
class EditorialBeat:
    kind: str
    values: tuple[float, ...] = ()
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class TimedEditorialBeat:
    """A narration-sized beat used to lock a visual to the spoken audio."""

    start: float
    end: float
    title: str
    kind: str
    values: tuple[float, ...] = ()
    voice_text: str = ""


_NUMBER = re.compile(r"(?<![A-Za-z])\$?\d+(?:\.\d+)?%?(?![A-Za-z])")


def _numbers(text: str) -> tuple[float, ...]:
    values: list[float] = []
    for match in _NUMBER.findall(text):
        try:
            values.append(float(match.replace("$", "").replace("%", "")))
        except ValueError:
            continue
    return tuple(values[:4])


def classify_scene(scene: Scene, index: int, total: int) -> EditorialBeat:
    text = " ".join((scene.heading, scene.narration, scene.visual_prompt, scene.search_terms)).lower()
    values = _numbers(scene.narration)
    # Topic-specific motion beats must win over generic evidence cards.  These
    # are intentionally small, deterministic vocabularies so the renderer can
    # draw a meaningful diagram without inventing factual imagery.
    if any(word in text for word in ("gulf stream", "atlantic", "northward", "eastern coast", "crossing the atlantic", "western europe", "arctic", "coasts", "river map", "satellite map")):
        return EditorialBeat("map", values)
    if any(word in text for word in ("ocean current", "currents", "warm water", "heat and moisture", "flow north", "circulatory system")):
        return EditorialBeat("flow", values)
    if any(word in text for word in ("sinks", "sinking", "denser", "deep-ocean", "deep ocean", "salinity difference")):
        return EditorialBeat("sinking", values)
    if any(word in text for word in ("globe", "world map", "across the globe", "continents", "regional")):
        return EditorialBeat("map", values)
    if any(word in text for word in ("temperature", "temperatures", "warm", "cold", "icy", "climate", "weather pattern")):
        return EditorialBeat("temperature", values)
    if any(word in text for word in ("shockwave", "shock wave", "thunder", "expand explosively", "expanding air")):
        return EditorialBeat("shockwave", values)
    if any(word in text for word in ("sun", "temperature comparison", "five times hotter")):
        return EditorialBeat("sun_compare", values)
    if any(word in text for word in ("kelvin", "heats the", "heats air", "thermal", "hot air")):
        return EditorialBeat("thermal", values)
    if any(word in text for word in ("lightning", "lightning bolt", "electrical energy", "electrical path")):
        return EditorialBeat("lightning", values)
    if index == 0 or any(word in text for word in ("imagine", "question", "mystery", "how did")):
        return EditorialBeat("hook", values)
    if index == total - 1 or any(word in text for word in ("conclusion", "takeaway", "legacy", "lesson")):
        return EditorialBeat("takeaway", values)
    if len(values) >= 2 and any(word in text for word in ("compare", "versus", "vs", "outperformed", "higher", "lower", "difference")):
        return EditorialBeat("comparison", values, ("A", "B"))
    if len(values) >= 1 and any(word in text for word in ("percent", "%", "rate", "growth", "return", "ratio", "number", "data")):
        return EditorialBeat("metric", values)
    if any(word in text for word in ("how", "process", "works", "steps", "mechanism", "system")):
        return EditorialBeat("process")
    return EditorialBeat("evidence", values)


def storyboard_for_scenes(scenes: list[Scene]) -> list[EditorialBeat]:
    return [classify_scene(scene, index, len(scenes)) for index, scene in enumerate(scenes)]


def storyboard_for_narration(scenes: list[Scene], captions: Sequence[Any]) -> list[TimedEditorialBeat]:
    """Build short, narration-aligned visual beats from timed subtitle cues.

    Scene timings are still the authoritative outer bounds, but visual changes happen
    at sentence/pause boundaries instead of once per long script scene.  This keeps
    the screen explaining the words that are currently being spoken.
    """
    if not scenes or not captions:
        return [
            TimedEditorialBeat(scene.start, scene.end, scene.heading, beat.kind, beat.values, scene.narration)
            for scene, beat in zip(scenes, storyboard_for_scenes(scenes))
        ]

    groups: list[tuple[Scene, float, float, str]] = []
    ordered = sorted(captions, key=lambda cue: float(getattr(cue, "start", 0.0)))
    for scene in scenes:
        scene_cues = [
            cue for cue in ordered
            if float(getattr(cue, "end", 0.0)) > scene.start and float(getattr(cue, "start", 0.0)) < scene.end
        ]
        if not scene_cues:
            groups.append((scene, scene.start, scene.end, scene.narration))
            continue
        start: float | None = None
        end = scene.start
        words: list[str] = []
        for cue in scene_cues:
            cue_start = max(scene.start, float(getattr(cue, "start", scene.start)))
            cue_end = min(scene.end, float(getattr(cue, "end", scene.end)))
            text = " ".join(str(getattr(cue, "text", "")).split())
            if not text or cue_end <= cue_start:
                continue
            if start is None:
                start = cue_start
            words.extend(text.split())
            end = cue_end
            sentence_end = text.rstrip().endswith((".", "?", "!", ";", ":"))
            if sentence_end or len(words) >= 16 or end - start >= 5.5:
                groups.append((scene, start, end, " ".join(words)))
                start, words = None, []
        if start is not None and words:
            groups.append((scene, start, end, " ".join(words)))

    if not groups:
        return [
            TimedEditorialBeat(scene.start, scene.end, scene.heading, beat.kind, beat.values, scene.narration)
            for scene, beat in zip(scenes, storyboard_for_scenes(scenes))
        ]

    result: list[TimedEditorialBeat] = []
    total = len(groups)
    for index, (scene, start, end, voice_text) in enumerate(groups):
        # Keep scene-specific visual hints in the classifier while making the
        # currently spoken sentence the dominant signal.
        synthetic = Scene(
            # Classify from the words being spoken.  Carrying the full scene
            # prompt here would make every cue inherit one broad keyword (for
            # example, every line in an ocean scene becoming the same "flow").
            heading="",
            narration=voice_text,
            visual_prompt="",
            search_terms="",
            source_ids=scene.source_ids,
        )
        beat = classify_scene(synthetic, index, total)
        result.append(TimedEditorialBeat(
            start=max(scene.start, start),
            end=min(scene.end, max(end, start + 0.05)),
            title=scene.heading,
            kind=beat.kind,
            values=beat.values,
            voice_text=voice_text,
        ))
    return result
