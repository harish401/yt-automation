from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .dynamic_assets import known_assets
from .models import Scene
from .semantic_scene_planner import SemanticScenePlan


# LLMs often return a more specific name than the vector library uses. These
# aliases preserve the semantic intent without collapsing the scene to a board.
ASSET_ALIASES = {
    "hubble_space_telescope": "telescope",
    "space_telescope": "telescope",
    "roman_telescope": "telescope",
    "launch_infrastructure": "launch_pad",
    "launch_site": "launch_pad",
    "rocket_launch": "rocket",
    "spacecraft": "telescope",
    "portrait": "operator",
    "scientist": "operator",
    "components": "telescope",
    "galaxies": "galaxy",
    "planet": "galaxy",
    "near_earth_object": "asteroid",
    "data": "monitor",
    "chart": "monitor",
    "void": "galaxy",
}


@dataclass(frozen=True)
class ResolvedAsset:
    object_id: str
    requested_asset: str
    resolved_asset: str
    source: str
    path: str | None = None
    confidence: float = 1.0
    fallback_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DynamicAssetResolver:
    """Resolve semantic object requests without silently substituting unrelated media."""

    def __init__(self, *, allow_stock: bool = True):
        self.allow_stock = allow_stock

    def resolve(self, plan: SemanticScenePlan, scene: Scene) -> list[ResolvedAsset]:
        resolved: list[ResolvedAsset] = []
        stock_path = Path(scene.asset_path).resolve() if scene.asset_path and Path(scene.asset_path).is_file() else None
        for index, raw in enumerate(plan.objects):
            requested = str(raw.get("asset", "")) if isinstance(raw, dict) else ""
            object_id = str(raw.get("id", f"object-{index + 1}")) if isinstance(raw, dict) else f"object-{index + 1}"
            normalized = requested.lower().strip().replace(" ", "_")
            alias = ASSET_ALIASES.get(normalized)
            if alias:
                normalized = alias
            if normalized in known_assets():
                source = "local_vector_alias" if alias else "local_vector"
                resolved.append(ResolvedAsset(object_id, requested, normalized, source, confidence=0.9 if alias else 1.0))
                continue
            if self.allow_stock and stock_path and stock_path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                query = " ".join(plan.asset_queries).lower()
                requested_tokens = set(re.findall(r"[a-z0-9]+", requested.lower()))
                query_tokens = set(re.findall(r"[a-z0-9]+", query))
                confidence = 0.55 if requested_tokens & query_tokens else 0.25
                if confidence >= 0.5:
                    resolved.append(ResolvedAsset(object_id, requested, "stock_image", "licensed_stock", str(stock_path), confidence))
                    continue
            # Never substitute a generic board for an unresolved semantic object.
            # The renderer will fail with this diagnostic before an MP4 can be
            # uploaded, making the missing mapping visible and actionable.
            resolved.append(ResolvedAsset(object_id, requested, "", "unresolved", confidence=0.0, fallback_reason=f"No local asset mapping for {requested!r}"))
        # A correlated SERP image is a real scene asset. Keep semantic vector
        # objects and add the photo as a background layer instead of silently
        # dropping the downloaded image.
        if stock_path and stock_path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
            resolved.append(ResolvedAsset("scene-photo", "scene_photo", "stock_image", "licensed_stock", str(stock_path), 0.8))
        if not resolved:
            resolved.append(ResolvedAsset("fallback", "", "", "unresolved", confidence=0.0, fallback_reason="Scene contained no visual objects"))
        return resolved

