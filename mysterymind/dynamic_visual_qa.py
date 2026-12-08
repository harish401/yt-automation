from __future__ import annotations

import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from .dynamic_asset_resolver import ResolvedAsset
from .semantic_scene_planner import SemanticScenePlan


class DynamicVisualQA:
    """Scene-level checks for semantic coverage and animation completeness."""

    def inspect(self, plans: list[SemanticScenePlan], resolved: list[list[ResolvedAsset]], video: Path | None = None,
                captions_path: Path | None = None) -> dict[str, Any]:
        scene_reports: list[dict[str, Any]] = []
        fingerprints: list[str] = []
        for plan, assets in zip(plans, resolved):
            asset_names = [asset.resolved_asset for asset in assets]
            # Reusing a hero object across a documentary is valid. Flag only
            # truly identical compositions, including layout/camera/actions.
            layout = [
                {"id": str(obj.get("id", "")), "asset": str(obj.get("asset", "")),
                 "x": obj.get("x"), "y": obj.get("y"), "scale": obj.get("scale")}
                for obj in plan.objects if isinstance(obj, dict)
            ]
            fingerprint = json.dumps({"environment": plan.environment, "camera": plan.camera.__dict__, "objects": layout, "actions": plan.actions}, sort_keys=True)
            fingerprints.append(fingerprint)
            warnings: list[str] = []
            if not plan.entities and not plan.objects:
                warnings.append("missing main visual subject")
            if not plan.animation_events:
                warnings.append("missing animation events")
            if plan.duration > 8 and len(plan.animation_events) < 2:
                warnings.append("static visual may be held too long")
            fallback_count = sum(asset.source == "procedural_fallback" for asset in assets)
            if fallback_count:
                warnings.append(f"generic fallback usage: {fallback_count}")
            unresolved_count = sum(asset.source == "unresolved" or not asset.resolved_asset for asset in assets)
            if unresolved_count:
                warnings.append(f"unresolved semantic assets: {unresolved_count}")
            for asset in assets:
                if asset.path and not Path(asset.path).is_file():
                    warnings.append(f"broken asset: {asset.path}")
            scene_reports.append({
                "scene_id": plan.scene_id,
                "narration": plan.narration,
                "main_visual_subject": plan.entities[0] if plan.entities else (asset_names[0] if asset_names else None),
                "environment": plan.environment,
                "assets_used": [asset.__dict__ for asset in assets],
                "animation_events": plan.animation_events,
                "fallback_reason": "; ".join(asset.fallback_reason or "" for asset in assets if asset.fallback_reason) or None,
                "quality_warnings": warnings,
            })
        counts = Counter(fingerprints)
        for report, fingerprint in zip(scene_reports, fingerprints):
            if fingerprint and counts[fingerprint] > 1:
                report["quality_warnings"].append("repeated scene composition")
        video_check = self._video_check(video) if video else {"checked": False}
        caption_check = {
            "checked": bool(captions_path),
            "passed": bool(captions_path and captions_path.is_file() and "-->" in captions_path.read_text(encoding="utf-8")) if captions_path else True,
        }
        critical = [report for report in scene_reports if any(
            "broken asset" in warning
            or "missing main" in warning
            or "unresolved semantic assets" in warning
            or "repeated scene composition" in warning
            for warning in report["quality_warnings"]
        )]
        return {"passed": not critical and video_check.get("passed", True) and caption_check["passed"], "scenes": scene_reports, "video": video_check, "captions": caption_check}

    @staticmethod
    def _video_check(video: Path | None) -> dict[str, Any]:
        if video is None:
            return {"checked": False, "passed": True}
        result = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)], capture_output=True, text=True, timeout=30, check=False)
        if result.returncode:
            return {"checked": True, "passed": False, "warning": "ffprobe rejected output"}
        try:
            payload = json.loads(result.stdout)
            stream = next(item for item in payload["streams"] if item.get("codec_type") == "video")
            duration = float(payload.get("format", {}).get("duration", 0))
            metadata_passed = stream.get("codec_name") == "h264" and stream.get("width") == 1920 and stream.get("height") == 1080 and duration > 0
            # Require a near-solid black frame for at least 250 ms before flagging it;
            # dark documentary backgrounds are intentionally allowed.
            blackdetect = subprocess.run(
                ["ffmpeg", "-hide_banner", "-i", str(video), "-vf", "blackdetect=d=0.25:pix_th=0.01:pic_th=0.999", "-an", "-f", "null", "-"],
                capture_output=True, text=True, timeout=120, check=False,
            )
            black_frames = "black_start:" in blackdetect.stderr
            return {
                "checked": True,
                "passed": metadata_passed and not black_frames,
                "duration_seconds": duration,
                "width": stream.get("width"),
                "height": stream.get("height"),
                "codec": stream.get("codec_name"),
                "black_frames": black_frames,
            }
        except (KeyError, StopIteration, TypeError, ValueError, json.JSONDecodeError):
            return {"checked": True, "passed": False, "warning": "video metadata was incomplete"}
