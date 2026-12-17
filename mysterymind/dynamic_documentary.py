from __future__ import annotations

import html
import json
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path

import cairosvg
import svgwrite

from .dynamic_asset_resolver import DynamicAssetResolver, ResolvedAsset
from .dynamic_assets import draw_image
from .dynamic_scene_graph import SceneGraph
from .dynamic_visual_qa import DynamicVisualQA
from .models import Scene
from .native_visuals import read_srt
from .semantic_scene_planner import SemanticScenePlanner, SemanticScenePlan
from .visual_director import build_visual_plan


logger = logging.getLogger("mysterymind.dynamic_documentary")
TAMIL_FONT_STACK = "Tamil Sangam MN, Tamil MN, Arial Unicode MS, sans-serif"


class DynamicDocumentaryRenderer:
    """Narration-driven vector renderer with semantic plans and object keyframes."""

    def __init__(self, ffmpeg: str = "ffmpeg", render_fps: int = 15,
                 planner: SemanticScenePlanner | None = None,
                 resolver: DynamicAssetResolver | None = None,
                 render_style: str | None = None):
        self.ffmpeg = shutil.which(ffmpeg) or ffmpeg
        self.render_fps = render_fps
        self.planner = planner or SemanticScenePlanner()
        self.resolver = resolver or DynamicAssetResolver()
        self.renderer_class = self.__class__.__name__
        self.render_style = (render_style or os.getenv("VIDEO_RENDER_STYLE", "unknown")).strip().lower()

    @staticmethod
    def _frame_svg(graph: SceneGraph, title: str, caption: str, category: str, clock: float, width: int = 1920, height: int = 1080, warnings_out: list[str] | None = None) -> str:
        drawing = svgwrite.Drawing(size=(width, height), profile="full")
        gradient = drawing.defs.add(drawing.linearGradient(id="dynamic-bg", start=(0, 0), end=(1, 1), gradientUnits="objectBoundingBox"))
        gradient.add_stop_color(0, "#071B2A")
        gradient.add_stop_color(1, "#174B55")
        drawing.add(drawing.rect(insert=(0, 0), size=(width, height), fill="url(#dynamic-bg)"))
        drawing.add(drawing.text("MYSTERYMIND / DYNAMIC DOCUMENTARY", insert=(74, 58), fill="#E8D8B7", font_size=20, font_weight="bold", opacity=0.8, font_family=TAMIL_FONT_STACK))
        drawing.add(drawing.text(html.escape(graph.environment.upper())[:70], insert=(width - 74, 58), fill="#E4B85E", font_size=18, font_weight="bold", text_anchor="end", font_family=TAMIL_FONT_STACK))
        drawing.add(drawing.text(html.escape(title)[:100], insert=(90, 150), fill="#F6F1E7", font_size=52, font_weight="bold", font_family=TAMIL_FONT_STACK))
        drawing.add(drawing.line(start=(90, 182), end=(680, 182), stroke="#E4B85E", stroke_width=6))
        warnings = graph.render(drawing, clock, width, height)
        if warnings_out is not None:
            warnings_out.extend(warnings)
        if caption:
            drawing.add(drawing.rect(insert=(250, 935), size=(1420, 72), rx=14, fill="#05070C", opacity=0.9))
            drawing.add(drawing.text(html.escape(caption)[:180], insert=(960, 980), fill="#F6F1E7", font_size=25, font_weight="bold", text_anchor="middle", font_family=TAMIL_FONT_STACK))
        return drawing.tostring()

    @staticmethod
    def _cinematic_frame_svg(graph: SceneGraph, title: str, caption: str, category: str,
                             clock: float, width: int = 1920, height: int = 1080,
                             warnings_out: list[str] | None = None) -> str:
        """Photo-led editorial frame; deliberately contains no legacy vector hero art."""
        drawing = svgwrite.Drawing(size=(width, height), profile="full")
        bg = drawing.defs.add(drawing.linearGradient(id="cinematic-shade", start=(0, 0), end=(0, 1), gradientUnits="objectBoundingBox"))
        bg.add_stop_color(0, "#050505", 0.08)
        bg.add_stop_color(0.58, "#050505", 0.10)
        bg.add_stop_color(1, "#050505", 0.92)
        side = drawing.defs.add(drawing.linearGradient(id="cinematic-side", start=(0, 0), end=(1, 0), gradientUnits="objectBoundingBox"))
        side.add_stop_color(0, "#050505", 0.78)
        side.add_stop_color(0.46, "#050505", 0.16)
        side.add_stop_color(1, "#050505", 0.0)
        photo = next((obj for obj in graph.objects if obj.asset == "stock_image" and obj.source_path), None)
        progress = max(0.0, min(1.0, clock / max(0.1, graph.duration)))
        if photo:
            # Slow documentary push-in and lateral drift, not a static card.
            zoom = 1.04 + 0.08 * progress
            drift = -28.0 + 56.0 * progress
            group = drawing.g(transform=f"translate({drift:.2f},0) scale({zoom:.5f})")
            drawn = draw_image(group, photo.source_path, width / 2, height / 2, 1.0, 0.0, 1.0)
            if drawn:
                drawing.add(group)
            elif warnings_out is not None:
                warnings_out.append("cinematic photo could not be drawn")
        else:
            drawing.add(drawing.rect(insert=(0, 0), size=(width, height), fill="#101114"))
        drawing.add(drawing.rect(insert=(0, 0), size=(width, height), fill="url(#cinematic-shade)"))
        drawing.add(drawing.rect(insert=(0, 0), size=(width, height), fill="url(#cinematic-side)"))
        drawing.add(drawing.text("TRENDY CAP  /  VISUAL BRIEF", insert=(82, 76), fill="#F0B84B", font_size=21, font_weight="bold", letter_spacing=2, font_family=TAMIL_FONT_STACK))
        drawing.add(drawing.text(html.escape(title)[:90], insert=(82, 220), fill="#FFFFFF", font_size=66, font_weight="bold", font_family=TAMIL_FONT_STACK))
        drawing.add(drawing.line(start=(84, 252), end=(370, 252), stroke="#F0B84B", stroke_width=6))
        if caption:
            drawing.add(drawing.text(html.escape(caption)[:150], insert=(84, 930), fill="#FFFFFF", font_size=31, font_weight="bold", font_family=TAMIL_FONT_STACK))
        drawing.add(drawing.text(f"{int(progress * 100):02d}%", insert=(1830, 76), fill="#FFFFFF", font_size=20, font_weight="bold", text_anchor="end", font_family=TAMIL_FONT_STACK))
        drawing.add(drawing.rect(insert=(84, 984), size=(1752, 4), fill="#FFFFFF", opacity=0.25))
        drawing.add(drawing.rect(insert=(84, 984), size=(1752 * progress, 4), fill="#F0B84B"))
        return drawing.tostring()

    @staticmethod
    def _resolved_plan(plan: SemanticScenePlan, assets: list[ResolvedAsset]) -> SemanticScenePlan:
        by_id = {asset.object_id: asset for asset in assets}
        objects = []
        for raw in plan.objects:
            item = dict(raw)
            resolved = by_id.get(str(item.get("id", "")))
            if resolved:
                item["asset"] = resolved.resolved_asset
                if resolved.path:
                    item["source_path"] = resolved.path
            objects.append(item)
        if "scene-photo" in by_id and not any(str(item.get("id")) == "scene-photo" for item in objects):
            photo = by_id["scene-photo"]
            objects.insert(0, {"id": "scene-photo", "asset": "stock_image", "source_path": photo.path,
                               "x": 960, "y": 540, "scale": 1.0, "opacity": 0.86, "layer": -10})
        return replace(plan, objects=objects)

    def render(self, scenes: list[Scene], audio_path: Path, subtitle_path: Path, output: Path,
               work_dir: Path, category: str, *, job_id: str | None = None) -> None:
        if not scenes or not audio_path.is_file() or not subtitle_path.is_file():
            raise RuntimeError("Dynamic documentary renderer requires scenes, narration audio, and subtitles")
        captions = read_srt(subtitle_path)
        visual_shots = build_visual_plan(scenes, captions)
        logger.info("dynamic renderer activated", extra={"job_id": job_id, "renderer_class": self.renderer_class, "video_render_style": self.render_style, "scene_count": len(scenes)})
        logger.info("semantic scene planner invoked", extra={"job_id": job_id, "planner_class": self.planner.__class__.__name__})
        plans = self.planner.plan(scenes, job_id=job_id)
        logger.info("semantic scene planner completed", extra={"job_id": job_id, "planner_class": self.planner.__class__.__name__, "planned_scene_count": len(plans)})
        resolved = [self.resolver.resolve(plan, scene) for plan, scene in zip(plans, scenes)]
        plans = [self._resolved_plan(plan, assets) for plan, assets in zip(plans, resolved)]
        graphs = [SceneGraph.from_plan(plan) for plan in plans]
        duration = max(scene.end for scene in scenes)
        root = work_dir / "dynamic-documentary"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        (root / "scene-plans.json").write_text(json.dumps([plan.to_dict() for plan in plans], ensure_ascii=False, indent=2), encoding="utf-8")
        (root / "scene-plans.json").chmod(0o600)
        (root / "asset-resolutions.json").write_text(json.dumps([[asset.to_dict() for asset in group] for group in resolved], ensure_ascii=False, indent=2), encoding="utf-8")
        (root / "asset-resolutions.json").chmod(0o600)
        timeline = {"engine": "dynamic_documentary", "duration": duration, "render_fps": self.render_fps, "scenes": [plan.to_dict() for plan in plans], "visual_shots": [shot.to_dict() for shot in visual_shots], "captions": [{"start": cue.start, "end": cue.end, "text": cue.text} for cue in captions]}
        (root / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
        (root / "timeline.json").chmod(0o600)
        diagnostics = []
        unresolved = []
        for plan, assets, graph in zip(plans, resolved, graphs):
            hero = graph.objects[0].asset if graph.objects else None
            unresolved_assets = [asset for asset in assets if asset.source == "unresolved" or not asset.resolved_asset]
            unresolved.extend(unresolved_assets)
            report = {
                "scene_id": plan.scene_id,
                "narration": plan.narration,
                "semantic_subject": plan.entities[0] if plan.entities else (hero or None),
                "resolved_asset": [asset.resolved_asset for asset in assets],
                "background": plan.environment,
                "hero_object": hero,
                "animation_events": plan.animation_events,
                "renderer_class": self.renderer_class,
                "renderer_function": "DynamicDocumentaryRenderer._frame_svg -> SceneGraph.render -> dynamic_assets.draw_asset",
                "fallback_used": any(asset.source in {"procedural_fallback", "unresolved"} for asset in assets),
                "fallback_reason": "; ".join(asset.fallback_reason or "" for asset in assets if asset.fallback_reason) or None,
                "drawn_assets": [obj.asset for obj in graph.objects],
                "draw_warnings": [],
            }
            diagnostics.append(report)
            logger.info("dynamic scene resolved", extra={"job_id": job_id, "scene_id": plan.scene_id, "semantic_subject": report["semantic_subject"], "resolved_asset": report["resolved_asset"], "background": report["background"], "hero_object": hero, "animation_events": plan.animation_events, "fallback_used": report["fallback_used"]})
        diagnostic_payload = {"video_render_style": self.render_style, "renderer_class": self.renderer_class, "planner_class": self.planner.__class__.__name__, "planner_invoked": True, "scenes": diagnostics}
        (root / "runtime-diagnostics.json").write_text(json.dumps(diagnostic_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (root / "runtime-diagnostics.json").chmod(0o600)
        if unresolved:
            detail = ", ".join(f"{item.object_id}:{item.requested_asset}" for item in unresolved[:8])
            raise RuntimeError(f"Dynamic semantic assets unresolved; refusing generic documentary_board fallback: {detail}")
        # macOS uses /private/tmp; Linux Instabox exposes the portable system
        # temp directory instead.
        frame_dir = Path(tempfile.mkdtemp(prefix="mysterymind-dynamic-"))
        try:
            total = max(1, int(duration * self.render_fps))
            scene_index = 0
            for frame_index in range(total):
                clock = frame_index / self.render_fps
                while scene_index + 1 < len(scenes) and clock >= scenes[scene_index].end:
                    scene_index += 1
                scene = scenes[scene_index]
                local_clock = max(0.0, clock - scene.start)
                caption = next((cue.text for cue in captions if cue.start <= clock < cue.end), "")
                frame_warnings: list[str] = []
                has_photo = any(obj.asset == "stock_image" and obj.source_path for obj in graphs[scene_index].objects)
                frame_renderer = self._cinematic_frame_svg if has_photo else self._frame_svg
                svg = frame_renderer(graphs[scene_index], scene.heading, caption, category, local_clock, warnings_out=frame_warnings)
                for warning in frame_warnings:
                    if warning not in diagnostics[scene_index]["draw_warnings"]:
                        diagnostics[scene_index]["draw_warnings"].append(warning)
                cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(frame_dir / f"frame_{frame_index:06d}.png"), output_width=1920, output_height=1080)
            silent = root / "visuals-only.mp4"
            result = subprocess.run([self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(self.render_fps), "-i", str(frame_dir / "frame_%06d.png"), "-vf", "fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(silent)], capture_output=True, text=True, timeout=3600, check=False)
            if result.returncode:
                raise RuntimeError(f"Dynamic frame encoding failed: {result.stderr[-2000:]}")
            output.parent.mkdir(parents=True, exist_ok=True)
            mux = subprocess.run([self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(silent), "-i", str(audio_path), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(output)], capture_output=True, text=True, timeout=1800, check=False)
            if mux.returncode:
                raise RuntimeError(f"Dynamic audio mux failed: {mux.stderr[-2000:]}")
            diagnostic_payload["scenes"] = diagnostics
            (root / "runtime-diagnostics.json").write_text(json.dumps(diagnostic_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (root / "runtime-diagnostics.json").chmod(0o600)
            qa = DynamicVisualQA().inspect(plans, resolved, output, subtitle_path)
            (root / "qa-report.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (root / "qa-report.json").chmod(0o600)
            if not qa["passed"]:
                raise RuntimeError("Dynamic visual QA failed; review dynamic-documentary/qa-report.json")
        finally:
            shutil.rmtree(frame_dir, ignore_errors=True)
