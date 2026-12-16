"""Narration-driven visual shot planning.

The planner is deterministic by design: the script/research pipeline remains the
source of truth, while this layer turns timed narration into short, inspectable
shots for the renderer.  It never invents factual values or asset URLs.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from .editorial_storyboard import TimedEditorialBeat, classify_scene, storyboard_for_narration
from .models import Scene


@dataclass(frozen=True)
class VisualShot:
    shot_id: int
    start: float
    end: float
    shot_type: str
    narration: str
    query: str
    motion: str
    source_ids: tuple[str, ...]
    scene_index: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_MOTION = {
    "hook": "push_in_then_reveal",
    "map": "map_pan_and_route_draw",
    "flow": "left_to_right_flow",
    "sinking": "downward_drift_and_depth_fade",
    "temperature": "thermometer_rise_and_color_shift",
    "comparison": "split_screen_counter_slide",
    "metric": "counter_up_then_hold",
    "process": "step_reveal_and_connector_draw",
    "lightning": "flash_then_arc_trace",
    "thermal": "heat_ripple_and_particle_rise",
    "shockwave": "radial_expand",
    "sun_compare": "orbit_zoom_and_scale_compare",
    "takeaway": "settle_and_highlight",
    "evidence": "slow_pan_with_focus_box",
}


def _query(scene: Scene, beat: TimedEditorialBeat) -> str:
    """Return an asset query from existing scene metadata, never narration alone."""
    values = [scene.visual_prompt.strip(), scene.search_terms.strip()]
    query = ", ".join(value for value in values if value)
    return query or beat.title or "documentary evidence"


def build_visual_plan(scenes: list[Scene], captions: Sequence[Any]) -> list[VisualShot]:
    """Build short narration-aligned shots for every spoken beat."""
    beats = storyboard_for_narration(scenes, captions)
    result: list[VisualShot] = []
    for index, beat in enumerate(beats, start=1):
        scene_index = next(
            (position for position, scene in enumerate(scenes, start=1)
             if beat.start < scene.end and beat.end > scene.start),
            1,
        )
        scene = scenes[scene_index - 1]
        scene_beat = classify_scene(scene, scene_index - 1, len(scenes))
        shot_type = beat.kind
        # Subtitle text can be a short hook ("Why?") while the scene metadata
        # carries the concrete subject. Prefer that subject-specific beat over
        # generic hook/evidence labels.
        if scene_beat.kind not in {"hook", "evidence", "takeaway"} and shot_type in {"hook", "evidence", "takeaway", "temperature"}:
            shot_type = scene_beat.kind
        result.append(VisualShot(
            shot_id=index,
            start=round(float(beat.start), 3),
            end=round(float(max(beat.end, beat.start + 0.05)), 3),
            shot_type=shot_type,
            narration=beat.voice_text or scene.narration,
            query=_query(scene, beat),
            motion=_MOTION.get(shot_type, "slow_pan_and_parallax"),
            source_ids=tuple(scene.source_ids),
            scene_index=scene_index,
        ))
    return result


def write_visual_plan(path: Path, shots: list[VisualShot]) -> None:
    """Persist the plan as a reviewable artifact next to the rendered episode."""
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "shots": [shot.to_dict() for shot in shots]}, ensure_ascii=False, indent=2), encoding="utf-8")
    path.chmod(0o600)

