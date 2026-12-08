from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class Topic:
    title: str
    category: str
    source: str = "bank"


@dataclass
class Source:
    source_id: str
    title: str
    url: str
    publisher: str
    retrieved_at: str
    source_type: str
    summary: str
    attribution: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Scene:
    heading: str
    narration: str
    visual_prompt: str
    search_terms: str
    source_ids: list[str]
    start: float = 0.0
    end: float = 0.0
    asset_path: str | None = None
    attribution: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Episode:
    title: str
    description: str
    tags: list[str]
    category_id: str
    script: str
    scenes: list[Scene]
    claims: list[dict[str, Any]]
    uncertainty_notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "description": self.description,
            "tags": self.tags,
            "category_id": self.category_id,
            "script": self.script,
            "scenes": [scene.to_dict() for scene in self.scenes],
            "claims": self.claims,
            "uncertainty_notes": self.uncertainty_notes,
        }
