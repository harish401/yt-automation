from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import svgwrite

from .dynamic_assets import draw_asset, draw_image
from .semantic_scene_planner import CameraPlan, SemanticScenePlan


@dataclass(frozen=True)
class Keyframe:
    time: float
    x: float
    y: float
    scale: float = 1.0
    rotation: float = 0.0
    opacity: float = 1.0


@dataclass
class SceneObject:
    object_id: str
    asset: str
    keyframes: list[Keyframe]
    layer: int = 0
    source_path: str | None = None

    def state_at(self, time: float) -> Keyframe:
        frames = sorted(self.keyframes, key=lambda item: item.time)
        if not frames:
            return Keyframe(0.0, 960, 540)
        if time <= frames[0].time:
            return frames[0]
        if time >= frames[-1].time:
            return frames[-1]
        for left, right in zip(frames, frames[1:]):
            if left.time <= time <= right.time:
                span = max(0.001, right.time - left.time)
                amount = max(0.0, min(1.0, (time - left.time) / span))
                eased = amount * amount * (3.0 - 2.0 * amount)
                return Keyframe(
                    time,
                    left.x + (right.x - left.x) * eased,
                    left.y + (right.y - left.y) * eased,
                    left.scale + (right.scale - left.scale) * eased,
                    left.rotation + (right.rotation - left.rotation) * eased,
                    left.opacity + (right.opacity - left.opacity) * eased,
                )
        return frames[-1]


@dataclass
class SceneGraph:
    duration: float
    camera: CameraPlan
    objects: list[SceneObject] = field(default_factory=list)
    environment: str = "documentary gradient"
    actions: list[str] = field(default_factory=list)

    @classmethod
    def from_plan(cls, plan: SemanticScenePlan) -> "SceneGraph":
        duration = max(0.5, plan.duration)
        objects: list[SceneObject] = []
        for index, raw in enumerate(plan.objects):
            if not isinstance(raw, dict):
                continue
            asset = str(raw.get("asset", ""))
            object_id = str(raw.get("id", f"object-{index + 1}"))
            x = float(raw.get("x", 960))
            y = float(raw.get("y", 540))
            scale = max(0.08, float(raw.get("scale", 1.0)))
            rotation = float(raw.get("rotation", 0.0))
            enter_from = str(raw.get("enter_from", "")).lower()
            start_x = x - 340 if enter_from == "left" else x + 340 if enter_from == "right" else x
            start_y = y + 240 if enter_from == "bottom" else y
            move_end = x + 90 if asset in {"route", "lightning", "warning_light"} else x
            frames = [
                Keyframe(0.0, start_x, start_y, scale * 0.82, rotation, 0.0),
                Keyframe(min(0.9, duration * 0.30), x, y, scale, rotation, 1.0),
                Keyframe(max(0.9, duration * 0.72), move_end, y, scale, rotation, 1.0),
                Keyframe(duration, move_end, y, scale * 1.02, rotation, 0.0 if raw.get("exit") else 1.0),
            ]
            objects.append(SceneObject(object_id, asset, frames, int(raw.get("layer", index)), str(raw.get("source_path")) if raw.get("source_path") else None))
        return cls(duration, plan.camera, objects, plan.environment, plan.actions)

    def camera_transform(self, time: float, width: int, height: int) -> str:
        progress = max(0.0, min(1.0, time / max(0.1, self.duration)))
        movement = self.camera.movement
        if movement in {"zoom", "push"}:
            zoom = 1.0 + 0.08 * progress
            return f"translate({width * (1 - zoom) / 2:.2f},{height * (1 - zoom) / 2:.2f}) scale({zoom:.5f})"
        if movement in {"pan", "tracking"}:
            pan = 100.0 * math.sin(progress * math.pi)
            return f"translate({pan:.2f},0)"
        # svgwrite validates transform values; an empty attribute is invalid
        # for static shots. Use an identity transform instead.
        return "translate(0,0)"

    def render(self, drawing: svgwrite.Drawing, time: float, width: int, height: int) -> list[str]:
        root = drawing.g(transform=self.camera_transform(time, width, height))
        warnings: list[str] = []
        for obj in sorted(self.objects, key=lambda item: item.layer):
            state = obj.state_at(time)
            if obj.asset == "stock_image" and obj.source_path:
                drawn = draw_image(root, obj.source_path, state.x, state.y, state.scale, state.rotation, state.opacity)
            else:
                drawn = draw_asset(root, obj.asset, state.x, state.y, state.scale, state.rotation, state.opacity, time)
            if not drawn:
                warnings.append(f"unknown asset: {obj.asset}")
        drawing.add(root)
        return warnings


def graph_from_plans(plans: list[SemanticScenePlan]) -> list[SceneGraph]:
    return [SceneGraph.from_plan(plan) for plan in plans]
