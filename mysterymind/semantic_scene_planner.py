from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from .llm import OllamaClient
from .models import Scene

logger = logging.getLogger("mysterymind.semantic_scene_planner")


@dataclass(frozen=True)
class CameraPlan:
    shot: str = "medium"
    movement: str = "static"


@dataclass(frozen=True)
class SemanticScenePlan:
    scene_id: int
    narration: str
    entities: list[str] = field(default_factory=list)
    environment: str = "abstract documentary space"
    objects: list[dict[str, Any]] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    camera: CameraPlan = field(default_factory=CameraPlan)
    visual_style: str = "minimalist_2d_documentary"
    asset_queries: list[str] = field(default_factory=list)
    animation_events: list[dict[str, Any]] = field(default_factory=list)
    duration: float = 5.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_WORD_RE = re.compile(r"[a-z0-9']+")


def _words(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower()))


def _fallback_plan(scene: Scene, scene_id: int) -> SemanticScenePlan:
    """Create a useful object plan when the local model is unavailable or vague."""
    text = scene.narration.lower()
    # visual_prompt is often deliberately English even for a Tamil narration;
    # include it so the deterministic renderer can still select concrete
    # objects when no second LLM call is available.
    tokens = _words(text + " " + scene.heading + " " + scene.visual_prompt)
    tamil_text = " ".join((scene.narration, scene.heading, scene.visual_prompt)).lower()
    objects: list[dict[str, Any]] = []
    actions: list[str] = []
    environment = "documentary gradient"
    camera = CameraPlan("medium", "push")

    def add(asset: str, object_id: str, x: float, y: float, scale: float = 1.0, **extra: Any) -> None:
        objects.append({"id": object_id, "asset": asset, "x": x, "y": y, "scale": scale, **extra})

    # Tamil prompts do not have ASCII tokens, so map common documentary nouns
    # explicitly before the English-token rules below. Every branch selects
    # real vector assets; none silently turns into documentary_board.
    if any(term in tamil_text for term in ("தொலைபேசி", "இணையம்", "phone", "internet")):
        environment = "digital communication studio"
        add("operator", "presenter", 540, 650, 0.9)
        add("monitor", "phone-network", 1250, 500, 1.0)
        add("route", "network-route", 1250, 500, 0.72)
        actions.append("messages travel across the network")
        camera = CameraPlan("medium", "pan")
    elif any(term in tamil_text for term in ("விளையாட்டு", "போட்டி", "sports", "competition")):
        environment = "community sports ground"
        add("operator", "player-one", 620, 650, 0.9)
        add("operator", "player-two", 1240, 650, 0.9)
        add("route", "score-path", 960, 430, 0.72)
        actions.append("players move through the competition")
        camera = CameraPlan("wide", "tracking")
    elif any(term in tamil_text for term in ("நகர", "கூட்ட", "வீட", "வாழ்வியல்", "மக்கள்", "தலைமுறை", "people", "city", "home")):
        environment = "changing city and community"
        add("building", "community-building", 1180, 610, 0.95)
        add("operator", "community-person", 580, 650, 0.9)
        add("road", "community-road", 960, 820, 0.75)
        actions.append("the camera travels from a home to a modern city")
        camera = CameraPlan("wide", "tracking")
    elif {"train", "railway", "tunnel", "tracks"} & tokens:
        environment = "dark railway tunnel"
        add("tunnel", "tunnel", 960, 520, 1.0)
        add("tracks", "tracks", 960, 820, 1.0)
        add("train", "train", 300, 700, 0.82, enter_from="left")
        actions.append("train travels through tunnel")
        camera = CameraPlan("wide", "tracking")
    elif {"security", "light", "red", "signal"} & tokens:
        environment = "industrial control corridor"
        add("control_room", "control-room", 960, 540, 1.0)
        add("warning_light", "warning-light", 1450, 270, 1.0)
        actions.append("warning light changes from amber to red")
        camera = CameraPlan("closeup", "zoom")
    elif {"operator", "control", "room", "monitor", "noticed"} & tokens:
        environment = "railway control room"
        add("control_room", "control-room", 960, 520, 1.0)
        add("operator", "operator", 540, 650, 1.0)
        add("monitor", "monitor", 1250, 470, 1.0)
        actions.append("operator turns toward monitor")
        camera = CameraPlan("medium", "pan")
    elif {"investigator", "investigators", "documents", "money", "disappeared", "millions"} & tokens:
        environment = "investigation table"
        add("investigation_table", "table", 960, 720, 1.0)
        add("documents", "documents", 800, 570, 1.0)
        add("money", "money", 1170, 610, 1.0)
        add("magnifying_glass", "magnifier", 1380, 430, 0.9)
        actions.append("documents and money are examined")
        camera = CameraPlan("closeup", "push")
    elif {"clock", "time", "seconds", "minutes"} & tokens:
        environment = "precision laboratory"
        add("clock", "clock", 960, 540, 1.0)
        actions.append("clock hands advance")
        camera = CameraPlan("closeup", "zoom")
    elif {"building", "house", "bank", "office"} & tokens:
        environment = "city street"
        add("building", "building", 960, 610, 1.0)
        add("road", "road", 960, 830, 1.0)
        actions.append("camera reveals the building")
        camera = CameraPlan("wide", "pan")
    elif {"storm", "weather", "lightning", "thunder", "rain"} & tokens:
        environment = "storm sky"
        add("weather", "weather", 960, 450, 1.0)
        add("lightning", "lightning", 1120, 500, 1.0)
        actions.append("lightning flashes across the sky")
        camera = CameraPlan("wide", "push")
    elif {"brain", "neural", "neurons", "data", "particles"} & tokens:
        environment = "neural research lab"
        add("monitor", "neural-monitor", 960, 500, 1.0)
        add("lightning", "signal", 1250, 430, 0.7)
        actions.append("neural signals pulse across the monitor")
        camera = CameraPlan("closeup", "zoom")
    elif {"ocean", "deep", "sea", "underwater", "bioluminescent"} & tokens:
        environment = "deep ocean"
        add("weather", "ocean-current", 930, 500, 1.0)
        add("asteroid", "bioluminescent-life", 1350, 640, 0.65)
        actions.append("camera descends while distant life pulses")
        camera = CameraPlan("wide", "push")
    elif {"sun", "solar", "rays", "light", "question", "curious", "science"} & tokens:
        environment = "observatory at sunrise"
        add("galaxy", "cosmic-subject", 1250, 430, 1.0)
        add("telescope", "observatory-telescope", 620, 650, 0.9)
        actions.append("telescope sweeps across the glowing sky")
        camera = CameraPlan("wide", "pan")
    elif {"map", "country", "countries", "border", "ocean"} & tokens:
        environment = "documentary map board"
        add("map", "map", 960, 550, 1.0)
        add("route", "route", 960, 550, 1.0)
        actions.append("route is traced across the map")
        camera = CameraPlan("aerial", "pan")
    elif {"constellation", "checklist", "takeaway", "conclusion", "sunrise", "presenter"} & tokens:
        environment = "warm observatory at sunrise"
        add("telescope", "final-telescope", 620, 630, 0.85)
        add("galaxy", "final-galaxy", 1320, 420, 1.0)
        actions.append("presenter points to the final constellation")
        camera = CameraPlan("medium", "push")
    elif {"ai", "artificial", "intelligence", "image", "generation", "prompt", "gemini", "banana", "chatgpt", "coding", "language", "model", "models", "digital", "artist", "educator", "researcher"} & tokens:
        # Product-comparison episodes need concrete visual objects even when
        # the model only returns prose such as "creative workspace". Keep the
        # mapping deterministic and local so the production renderer never
        # falls back to a generic documentary board.
        environment = "AI image generation studio"
        layout = scene_id % 3
        if layout == 1:
            add("operator", "creator", 560, 650, 0.9)
            add("monitor", "gemini-canvas", 1280, 500, 1.0)
            add("route", "prompt-flow", 960, 500, 0.72)
        elif layout == 2:
            add("monitor", "chatgpt-canvas", 620, 500, 1.0)
            add("documents", "prompt-notes", 1320, 620, 0.8)
            add("route", "comparison-flow", 960, 480, 0.72)
        else:
            add("operator", "researcher", 620, 650, 0.88)
            add("monitor", "model-output", 1320, 500, 1.0)
            add("route", "evaluation-flow", 970, 500, 0.72)
        actions.append("prompts become images and the two model outputs are compared")
        camera = CameraPlan("wide", "pan")
    elif {"nasa", "telescope", "space", "galaxy", "cosmic", "universe", "roman", "hubble", "asteroid", "planet", "gaia", "milky", "star", "stars", "dark", "matter", "cluster", "clusters", "astronomy", "astronomical", "galactic", "orbit", "exoplanet"} & tokens:
        # Keep the deterministic fallback topic-aware when the LLM returns an
        # incomplete object schema. A generic board must never replace a
        # narration about a spacecraft or an astronomical object.
        environment = "deep space observatory"
        if {"rocket", "launch", "kennedy"} & tokens:
            add("rocket", "rocket", 560, 650, 1.0)
            add("launch_pad", "launch-pad", 1260, 700, 1.0)
            actions.append("rocket rises from the launch pad")
            camera = CameraPlan("wide", "tracking")
        else:
            layout = scene_id % 3
            if layout == 1:
                add("telescope", "telescope", 620, 610, 1.0)
                add("galaxy", "galaxy", 1370, 420, 1.0)
            elif layout == 2:
                add("galaxy", "galaxy", 960, 420, 1.25)
                add("telescope", "telescope", 1220, 700, 0.82)
            else:
                add("telescope", "telescope", 1240, 570, 0.9)
                add("galaxy", "galaxy", 560, 420, 1.15)
            if {"asteroid", "planet", "defense"} & tokens:
                add("asteroid", "asteroid", 1480 if layout != 2 else 520, 730, 0.75)
                actions.append("telescope tracks a moving object")
            elif {"dark", "matter", "data", "machine", "learning"} & tokens:
                add("monitor", "data-monitor", 1460 if layout != 2 else 500, 680, 0.82)
                actions.append("data reveals an invisible structure around the galaxy")
            else:
                actions.append("telescope reveals a field of distant galaxies")
            camera = CameraPlan("wide", "pan")
    else:
        # An unmapped narration is an error, not permission to show a generic
        # board. The renderer will emit a diagnostic and refuse the job until
        # a semantic asset mapping is available.
        actions.append("semantic asset mapping required")

    # Give repeated semantic subjects a deliberate composition variant. This
    # keeps a long documentary from reusing the exact same layout while still
    # allowing a telescope or rocket to recur when the narration requires it.
    if objects:
        drift_x = ((scene_id % 5) - 2) * 42
        drift_y = ((scene_id % 4) - 1.5) * 22
        for item in objects:
            item["x"] = float(item.get("x", 960)) + drift_x
            item["y"] = float(item.get("y", 540)) + drift_y

    events = [
        {"type": "enter", "target": item["id"], "at": 0.0, "duration": 0.9}
        for item in objects
    ]
    for item in objects:
        if item["id"] in {"train", "route", "lightning", "warning-light", "rocket", "telescope", "galaxy", "asteroid", "launch-pad"}:
            events.append({"type": "move", "target": item["id"], "at": 0.9, "duration": 2.4})
    return SemanticScenePlan(
        scene_id=scene_id,
        narration=scene.narration,
        entities=sorted(tokens & {"train", "tunnel", "operator", "documents", "money", "map", "clock", "building", "light", "lightning", "rocket", "telescope", "galaxy", "asteroid", "satellite", "planet"}),
        environment=environment,
        objects=objects,
        actions=actions,
        camera=camera,
        asset_queries=[scene.search_terms or scene.heading],
        animation_events=events,
        duration=max(0.5, scene.end - scene.start),
    )


class SemanticScenePlanner:
    """Turn narration into structured visual direction, with a safe local fallback."""

    def __init__(self, llm: OllamaClient | None = None):
        self.llm = llm

    def plan(self, scenes: list[Scene], *, job_id: str | None = None) -> list[SemanticScenePlan]:
        if not scenes:
            return []
        fallback = [_fallback_plan(scene, index + 1) for index, scene in enumerate(scenes)]
        if self.llm is None:
            return fallback
        payload = [
            {"scene_id": index + 1, "narration": scene.narration, "heading": scene.heading,
             "visual_prompt": scene.visual_prompt, "duration": max(0.5, scene.end - scene.start)}
            for index, scene in enumerate(scenes)
        ]
        prompt = f"""Create a semantic visual plan for every narration scene below.
Return JSON only: {{\"scenes\":[...]}}.
Each scene must contain scene_id, narration, entities, environment, objects, actions,
camera={{shot,movement}}, visual_style, asset_queries, animation_events, duration.
Objects must use short asset names such as train, tunnel, tracks, building, operator,
monitor, documents, money, map, route, clock, weather, lightning, road, tree, or
documentary_board. Animation events must name a target object and a type such as
enter, move, reveal, pulse, or exit. Do not invent text or numeric facts.

SCENES:
{json.dumps(payload, ensure_ascii=False)}"""
        try:
            raw = self.llm.generate_json(prompt, temperature=0.1, num_predict=6000, purpose="semantic_scene_plan", job_id=job_id)
            items = raw.get("scenes") if isinstance(raw, dict) else None
            if not isinstance(items, list):
                raise ValueError("semantic planner did not return scenes")
            by_id = {int(item.get("scene_id")): item for item in items if isinstance(item, dict) and str(item.get("scene_id", "")).isdigit()}
            result: list[SemanticScenePlan] = []
            for index, base in enumerate(fallback, 1):
                item = by_id.get(index)
                result.append(self._normalize(item, base) if item else base)
            return result
        except Exception as exc:  # planner failure must not stop a render
            logger.warning("semantic planner failed; using deterministic scene plans", extra={"job_id": job_id, "error_type": type(exc).__name__})
            return fallback

    @staticmethod
    def _normalize(item: dict[str, Any], base: SemanticScenePlan) -> SemanticScenePlan:
        camera_raw = item.get("camera") if isinstance(item.get("camera"), dict) else {}
        shot = str(camera_raw.get("shot", base.camera.shot))
        movement = str(camera_raw.get("movement", base.camera.movement))
        if shot not in {"wide", "medium", "closeup", "aerial"}:
            shot = base.camera.shot
        if movement not in {"pan", "zoom", "tracking", "static", "push"}:
            movement = base.camera.movement
        objects = item.get("objects")
        if not isinstance(objects, list) or not objects:
            objects = base.objects
        clean_objects = [obj for obj in objects if isinstance(obj, dict) and obj.get("asset")]
        environment_text = str(item.get("environment", base.environment)).lower()
        space_assets = {"rocket", "launch_pad", "telescope", "galaxy", "asteroid", "map", "route", "monitor"}
        if base.objects and any(term in environment_text for term in ("space", "galaxy", "cosmic", "milky", "astronom")):
            proposed_assets = {str(obj.get("asset", "")).lower().replace(" ", "_") for obj in clean_objects}
            if proposed_assets and not proposed_assets & space_assets:
                clean_objects = base.objects
        return SemanticScenePlan(
            scene_id=base.scene_id,
            narration=base.narration,
            entities=[str(x) for x in item.get("entities", base.entities) if str(x).strip()][:12],
            environment=str(item.get("environment", base.environment))[:160],
            objects=clean_objects or base.objects,
            actions=[str(x) for x in item.get("actions", base.actions) if str(x).strip()][:8],
            camera=CameraPlan(shot, movement),
            visual_style="minimalist_2d_documentary",
            asset_queries=[str(x) for x in item.get("asset_queries", base.asset_queries) if str(x).strip()][:6],
            animation_events=[x for x in item.get("animation_events", base.animation_events) if isinstance(x, dict)] or base.animation_events,
            duration=max(0.5, float(item.get("duration", base.duration))),
        )
