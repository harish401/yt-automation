from __future__ import annotations

import fcntl
import json
import logging
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .alerts import send_failure_alert
from .config import Settings
from .db import Database
from .llm import OllamaClient
from .models import Episode, Scene, Source, Topic
from .quality import QualityGate
from .publishing import next_publish_time, publish_configuration
from .research import Researcher, citations_markdown
from .scene_planning import ScenePlanner
from .script_generation import ScriptGenerator
from .stock_assets import PexelsClient, SerpApiImageClient, PollinationsImageClient
from .pixabay import PixabayClient
from .subtitles import build_srt
from .thumbnail import create_thumbnail
from .topics import TopicSelector, get_or_create_daily_job, today_key
from .trend_discovery import GoogleTrendsScout, TrendTopicSelector, candidates_from_snapshot
from .tts import PiperTTS, adjust_audio_length, concatenate_wav, probe_duration
from .unsplash import UnsplashClient
from .utils import safe_json_write, sha256_file
from .youtube_upload import ResumableYouTubeUploader, create_upload_client

logger = logging.getLogger("mysterymind.pipeline")


def _valid_video_file(path: Path) -> bool:
    """Return true only for a finalized, probeable video container."""
    if not path.is_file() or path.stat().st_size < 10_000:
        return False
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    try:
        return result.returncode == 0 and float(result.stdout.strip()) > 0
    except (TypeError, ValueError):
        return False


def _load_sources(path: Path) -> list[Source]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Source(**item) for item in data]


def _load_episode(path: Path) -> Episode:
    data = json.loads(path.read_text(encoding="utf-8"))
    scenes = [Scene(**item) for item in data.pop("scenes")]
    return Episode(scenes=scenes, **data)


def _local_visual_assets(work_dir: Path, scenes: list[Scene]) -> list[dict[str, Any]]:
    """Attach explicitly curated, job-local media from manual_assets.json."""
    manifest_path = work_dir / "manual_assets.json"
    if not manifest_path.is_file():
        return []
    try:
        records = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("manual_assets.json could not be read") from exc
    if not isinstance(records, list):
        raise RuntimeError("manual_assets.json must contain a JSON array")

    attached: list[dict[str, Any]] = []
    allowed_suffixes = {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm"}
    for item in records:
        if not isinstance(item, dict):
            raise RuntimeError("Each manual asset entry must be an object")
        try:
            index = int(item["scene"]) - 1
            media_path = (work_dir / str(item["path"])).resolve()
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("Each manual asset needs a one-based scene and a relative path") from exc
        if not 0 <= index < len(scenes):
            raise RuntimeError("manual_assets.json references a scene outside this episode")
        if not media_path.is_relative_to(work_dir.resolve()) or not media_path.is_file():
            raise RuntimeError("Manual media must exist inside the episode output folder")
        if media_path.suffix.lower() not in allowed_suffixes:
            raise RuntimeError("Manual media must be an image or video file")
        provider = str(item.get("provider") or "Curated media").strip()[:120]
        source_url = str(item.get("source_url") or "").strip()
        license_url = str(item.get("license_url") or "").strip()
        if not source_url.startswith("https://") or not license_url.startswith("https://"):
            raise RuntimeError("Manual media entries need HTTPS source and license links")
        credit = str(item.get("credit") or provider).strip()[:240]
        attribution = {
            "provider": provider,
            "credit": credit,
            "source_url": source_url,
            "license_url": license_url,
            "media_type": "video" if media_path.suffix.lower() in {".mp4", ".mov", ".webm"} else "image",
        }
        if item.get("description"):
            attribution["description"] = str(item["description"])[:300]
        scenes[index].asset_path = str(media_path)
        scenes[index].attribution = attribution
        attached.append({"scene": index + 1, "local_path": str(media_path), **attribution})
    return attached


class Pipeline:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        *,
        researcher: Any | None = None,
        script_generator: Any | None = None,
        tts: Any | None = None,
        stock: Any | None = None,
        renderer: Any | None = None,
        quality_gate: Any | None = None,
        thumbnail_fn: Any | None = None,
        uploader: Any | None = None,
    ):
        self.settings, self.db = settings, db
        self.researcher = researcher or Researcher(settings)
        llm = OllamaClient(settings)
        if script_generator is not None:
            self.script_generator = script_generator
        else:
            # The configured Piper voice speaks roughly 2.2–2.4 words/sec.
            # Make the requested runtime explicit so a “10 minute” run does
            # not silently produce a two-minute cut.
            try:
                target_minutes = float(os.getenv("MYSTERYMIND_TARGET_MINUTES", "7"))
            except ValueError:
                target_minutes = 7.0
            # Keep short previews genuinely short: Piper averages about
            # 136 spoken words/minute, so a three-minute request is roughly
            # 400 words rather than the old hard 650-word floor.
            target_words = int(max(300, min(1800, round(target_minutes * 136))))
            self.script_generator = ScriptGenerator(
                llm,
                min_words=round(target_words * 0.90),
                max_words=round(target_words * 1.10),
                source_recovery=lambda topic, sources, error: self.researcher.search(
                    f"{topic.title}. Verify this rejected evidence claim with primary sources: {error[:500]}", supplemental=sources,
                ),
            )
        self.tts = tts or PiperTTS(settings)
        if stock is not None:
            self.stock = stock
        elif settings.stock_provider == "ollama":
            from .stock_assets import OllamaImageClient
            self.stock = OllamaImageClient(settings)
        elif settings.stock_provider in {"huggingface", "hf"}:
            from .stock_assets import HuggingFaceImageClient
            self.stock = HuggingFaceImageClient(settings)
        elif settings.stock_provider in {"pixabay", "auto"}:
            self.stock = PixabayClient(settings)
        elif settings.stock_provider == "unsplash":
            self.stock = UnsplashClient(settings)
        else:
            self.stock = PexelsClient(settings)
        from .rendering import FFmpegRenderer
        if settings.video_render_style == "coded_editorial":
            from .coded_editorial import CodedEditorialRenderer
            self.renderer = renderer or CodedEditorialRenderer()
            self.quality_gate = quality_gate or QualityGate(db, daily_upload_limit=int(os.getenv("YOUTUBE_DAILY_UPLOAD_LIMIT", "100")))
            self.thumbnail_fn = thumbnail_fn or create_thumbnail
            self.uploader = uploader
            return
        if settings.video_render_style == "animated_2d":
            from .svg_documentary import SVGDocumentaryRenderer
            self.renderer = renderer or SVGDocumentaryRenderer()
            self.quality_gate = quality_gate or QualityGate(db, daily_upload_limit=int(os.getenv("YOUTUBE_DAILY_UPLOAD_LIMIT", "100")))
            self.thumbnail_fn = thumbnail_fn or create_thumbnail
            self.uploader = uploader
            return
        if settings.video_render_style == "dynamic_documentary":
            from .dynamic_documentary import DynamicDocumentaryRenderer
            from .semantic_scene_planner import SemanticScenePlanner
            # Search-backed image runs should be deterministic and fast: the
            # scene planner already has a safe operator/monitor fallback when
            # no LLM client is supplied.  Avoid an extra Ollama call here,
            # which can block a render for minutes and does not affect the
            # downloaded visual assets.
            planner_client = None if settings.stock_provider in {"serpapi", "ollama", "huggingface", "hf"} else OllamaClient(settings)
            self.renderer = renderer or DynamicDocumentaryRenderer(planner=SemanticScenePlanner(planner_client), render_style=settings.video_render_style)
            logger.info("renderer selected", extra={"video_render_style": settings.video_render_style, "renderer_class": self.renderer.__class__.__name__, "semantic_planner_class": self.renderer.planner.__class__.__name__})
            self.quality_gate = quality_gate or QualityGate(db, daily_upload_limit=int(os.getenv("YOUTUBE_DAILY_UPLOAD_LIMIT", "100")))
            self.thumbnail_fn = thumbnail_fn or create_thumbnail
            self.uploader = uploader
            return
        if settings.video_render_style == "cartoon_documentary":
            from .cartoon_documentary import CartoonDocumentaryRenderer
            self.renderer = renderer or CartoonDocumentaryRenderer()
            logger.info("renderer selected", extra={"video_render_style": settings.video_render_style, "renderer_class": self.renderer.__class__.__name__})
            self.quality_gate = quality_gate or QualityGate(db, daily_upload_limit=int(os.getenv("YOUTUBE_DAILY_UPLOAD_LIMIT", "100")))
            self.thumbnail_fn = thumbnail_fn or create_thumbnail
            self.uploader = uploader
            return
        stickman_enabled = settings.video_render_style in {"stickman", "stickman_with_shorts", "editorial_with_shorts"}
        editorial_enabled = settings.video_render_style in {"editorial", "editorial_with_shorts"}
        # image_storyboard is deliberately asset-first: each downloaded image
        # is the only visual for its narration scene.  No legacy title cards,
        # stickman overlays, or generic editorial art are composited on top.
        self.renderer = renderer or FFmpegRenderer(
            stickman_enabled=stickman_enabled,
            editorial_enabled=editorial_enabled,
            overlay_scene_cards=settings.video_render_style != "image_storyboard",
        )
        self.quality_gate = quality_gate or QualityGate(db, daily_upload_limit=int(os.getenv("YOUTUBE_DAILY_UPLOAD_LIMIT", "100")))
        self.thumbnail_fn = thumbnail_fn or create_thumbnail
        self.uploader = uploader

    def job_dir(self, job: dict) -> Path:
        return self.settings.output_dir / job["day_key"][:7] / f"{job['day_key']}_{job['id']}"

    def run_daily(self, *, dry_run: bool = False, auto_publish: bool = False, day_key_suffix: str | None = None) -> dict:
        llm = OllamaClient(self.settings)

        def generate_topic(category: str, used: set[str]) -> str:
            result = llm.generate_json(
                f"Suggest exactly one original, well-researchable educational documentary topic in category {category}. Avoid these normalized previous topics: {', '.join(sorted(used))}. Return JSON {{\"topic\":\"...\"}}. No unsupported mystery claims.",
                num_predict=150,
            )
            return str(result.get("topic", ""))

        daily_key = today_key(self.settings.timezone)
        if day_key_suffix:
            daily_key = f"{daily_key}-{day_key_suffix}"
        existing = self.db.get_job_for_day(daily_key)
        trend = None
        if existing:
            job, created = existing, False
        else:
            try:
                candidates = GoogleTrendsScout(self.settings).discover()
                category_names = list(TopicSelector(self.settings, self.db).bank)
                trend = TrendTopicSelector(llm, category_names).choose(candidates)
                logger.info(
                    "daily trend discovery completed",
                    extra={"stage": "topic", "event": "trend_discovery_completed", "candidate_count": len(candidates), "selected": bool(trend), "regions": list(self.settings.trend_regions)},
                )
            except (OSError, RuntimeError, ValueError) as exc:
                logger.warning("daily trend discovery failed; using topic bank", extra={"stage": "topic", "event": "trend_discovery_failed", "error_type": type(exc).__name__})
            preferred = trend.topic if trend else None
            job, created = get_or_create_daily_job(self.settings, self.db, generate_topic, preferred_topic=preferred, day_key=daily_key)
            trend_was_selected = bool(
                created and trend and job.get("origin") == "google_trends"
                and job.get("topic") == trend.topic.title
            )
            if trend_was_selected:
                trend_dir = self.job_dir(job)
                trend_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
                safe_json_write(trend_dir / "trending.json", trend.to_dict())
            logger.info(
                "daily topic selected",
                extra={
                    "stage": "topic", "event": "daily_topic_selected",
                    "job_id": job.get("id"), "origin": job.get("origin", "bank"),
                    "trend_selected": trend_was_selected,
                },
            )
        if job["status"] in {"running", "completed", "completed_dry_run", "scheduled", "private_uploaded"} or (job["status"] in {"ready", "publish_blocked"} and not auto_publish):
            return {"job": job, "started": False, "created": created}
        try:
            result = self.run_job(job["id"], dry_run=dry_run, auto_publish=auto_publish)
            return {"job": result, "started": True, "created": created}
        except RuntimeError:
            # A trend is an interest signal, not evidence. If its source
            # packet cannot support a safe script, keep the failed trend job
            # for auditability and generate one bank-topic fallback so the
            # daily worker can still produce a researched episode.
            if job.get("origin") != "google_trends" or auto_publish:
                raise
            fallback_key = f"{daily_key}-fallback"
            fallback_job, fallback_created = get_or_create_daily_job(
                self.settings, self.db, generate_topic, preferred_topic=None, day_key=fallback_key,
            )
            logger.warning(
                "trend topic could not pass evidence audit; using a topic-bank fallback",
                extra={"stage": "topic", "event": "trend_fallback_selected", "failed_job_id": job.get("id"),
                       "fallback_job_id": fallback_job.get("id")},
            )
            fallback_result = self.run_job(fallback_job["id"], dry_run=dry_run, auto_publish=False)
            return {"job": fallback_result, "started": True, "created": fallback_created, "fallback_from": job.get("id")}

    def run_job(self, job_id: str, *, dry_run: bool = False, auto_publish: bool = False) -> dict:
        lock_path = self.settings.data_dir / "worker.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+") as lock_file:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Another MysteryMind job is already running") from exc
            try:
                return self._run_locked(job_id, dry_run=dry_run, auto_publish=auto_publish)
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _run_locked(self, job_id: str, *, dry_run: bool, auto_publish: bool) -> dict:
        job = self.db.get_job(job_id)
        if not job:
            raise ValueError(f"Unknown job id {job_id}")
        if job["status"] in {"completed", "completed_dry_run", "scheduled", "private_uploaded"}:
            return job
        try:
            result = json.loads(job.get("result_json") or "{}")
        except json.JSONDecodeError:
            result = {}
        if result.get("asset_kind") == "short":
            if not auto_publish:
                raise RuntimeError("A Short upload retry needs the explicit scheduled publishing path; no YouTube request was made.")
            self.db.update_job(job_id, attempts=int(job["attempts"]) + 1, error=None)
            from .shorts_publish import resume_short_upload
            uploader = self.uploader or create_upload_client(self.settings, self.db)
            try:
                return resume_short_upload(self.settings, self.db, job, uploader)
            except Exception as exc:
                send_failure_alert(self.settings, f"MysteryMind Short upload failed: {job_id}", f"{type(exc).__name__}: {str(exc)[:1200]}")
                raise
        self.db.update_job(job_id, status="running", stage="research", error=None, attempts=int(job["attempts"]) + 1)
        work_dir = self.job_dir(job)
        work_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            logger.info("job started", extra={"job_id": job_id, "stage": "research", "event": "job_started", "attempt": int(job["attempts"]) + 1, "mode": "dry_run" if dry_run else "local_only"})
            stage_started = time.monotonic()
            logger.info("preflight checks started", extra={"job_id": job_id, "stage": "research", "event": "preflight_started"})
            self._preflight()
            logger.info("preflight checks passed", extra={"job_id": job_id, "stage": "research", "event": "preflight_completed", "elapsed_seconds": round(time.monotonic() - stage_started, 1)})
            # Stage 1: research sources and store retrieval metadata.
            sources_path = work_dir / "research.json"
            cached_sources = sources_path.is_file()
            stage_started = time.monotonic()
            logger.info("research stage started", extra={"job_id": job_id, "stage": "research", "event": "stage_started", "cache_hit": cached_sources})
            if sources_path.is_file():
                sources = _load_sources(sources_path)
            else:
                trend_path = work_dir / "trending.json"
                supplemental = []
                if trend_path.is_file():
                    try:
                        supplemental = candidates_from_snapshot(json.loads(trend_path.read_text(encoding="utf-8")))
                    except (OSError, json.JSONDecodeError, TypeError):
                        logger.warning("saved trend metadata could not be read", extra={"job_id": job_id, "stage": "research", "event": "trend_metadata_unreadable"})
                sources = self.researcher.search(job["topic"], job_id=job_id, supplemental=supplemental)
                if len({source.url for source in sources if source.source_type != "encyclopedia"}) < 2:
                    raise RuntimeError("Research did not return two independent source URLs")
                self.db.add_sources(job_id, [source.to_dict() for source in sources])
                safe_json_write(sources_path, [source.to_dict() for source in sources])
                (work_dir / "citations.md").write_text(citations_markdown(sources), encoding="utf-8")
                (work_dir / "citations.md").chmod(0o600)
            logger.info("research stage completed", extra={"job_id": job_id, "stage": "research", "event": "stage_completed", "source_count": len(sources), "cache_hit": cached_sources, "elapsed_seconds": round(time.monotonic() - stage_started, 1)})
            self.db.update_job(job_id, stage="script")

            # Stage 2: create a source-linked script, claims, metadata, and scene plan.
            episode_path = work_dir / "episode.json"
            cached_episode = episode_path.is_file()
            stage_started = time.monotonic()
            logger.info("script stage started", extra={"job_id": job_id, "stage": "script", "event": "stage_started", "cache_hit": cached_episode})
            if episode_path.is_file():
                episode = _load_episode(episode_path)
            else:
                episode = self.script_generator.generate(
                    Topic(job["topic"], job["category"], str(job.get("origin") or "bank")),
                    sources,
                    job_id=job_id,
                )
                safe_json_write(episode_path, episode.to_dict())
                (work_dir / "script.txt").write_text(episode.script + "\n", encoding="utf-8")
                (work_dir / "script.txt").chmod(0o600)
            # A targeted evidence-recovery pass may have replaced/augmented
            # the original research packet. Persist the packet used by the
            # accepted script so later quality checks and citations match it.
            safe_json_write(sources_path, [source.to_dict() for source in sources])
            self.db.add_sources(job_id, [source.to_dict() for source in sources])
            (work_dir / "citations.md").write_text(citations_markdown(sources), encoding="utf-8")
            (work_dir / "citations.md").chmod(0o600)
            logger.info("script stage completed", extra={"job_id": job_id, "stage": "script", "event": "stage_completed", "scene_count": len(episode.scenes), "word_count": len(episode.script.split()), "cache_hit": cached_episode, "elapsed_seconds": round(time.monotonic() - stage_started, 1)})
            thumbnail = work_dir / "thumbnail.jpg"
            logger.info("thumbnail generation started", extra={"job_id": job_id, "stage": "script", "event": "thumbnail_started"})
            thumbnail_spec_path = work_dir / "thumbnail.json"
            if thumbnail_spec_path.is_file():
                try:
                    thumbnail_spec = json.loads(thumbnail_spec_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise RuntimeError("thumbnail.json could not be read") from exc
                if not isinstance(thumbnail_spec, dict):
                    raise RuntimeError("thumbnail.json must contain a JSON object")
                background = thumbnail_spec.get("background")
                background_path = (work_dir / str(background)).resolve() if background else None
                if background_path and (not background_path.is_relative_to(work_dir.resolve()) or not background_path.is_file()):
                    raise RuntimeError("Thumbnail background must exist inside this episode output folder")
                self.thumbnail_fn(
                    str(thumbnail_spec.get("headline") or episode.title), thumbnail, work_dir,
                    background_path=background_path,
                    eyebrow=str(thumbnail_spec.get("eyebrow") or "MYSTERYMIND ORIGINAL DOCUMENTARY"),
                    subtitle=str(thumbnail_spec.get("subtitle") or ""),
                )
            else:
                self.thumbnail_fn(episode.title, thumbnail, work_dir)
            logger.info("thumbnail generation completed", extra={"job_id": job_id, "stage": "script", "event": "thumbnail_completed", "bytes": thumbnail.stat().st_size if thumbnail.is_file() else 0})
            self.db.update_job(job_id, stage="narration")

            # Stage 3: one Piper voice, one process call per scene; no concurrent model loads.
            stage_started = time.monotonic()
            logger.info("narration stage started", extra={"job_id": job_id, "stage": "narration", "event": "stage_started", "scene_count": len(episode.scenes)})
            wav_paths, raw_durations = self.tts.synthesize(episode.scenes, work_dir, job_id=job_id)
            logger.info("narration scene synthesis finished", extra={"job_id": job_id, "stage": "narration", "event": "tts_scenes_completed", "scene_count": len(wav_paths), "elapsed_seconds": round(time.monotonic() - stage_started, 1)})
            audio_started = time.monotonic()
            logger.info("narration audio assembly started", extra={"job_id": job_id, "stage": "narration", "event": "audio_assembly_started"})
            assembled_audio = work_dir / "audio" / "narration-raw.wav"
            concatenate_wav(wav_paths, assembled_audio)
            narration = work_dir / "audio" / "narration.wav"
            raw_duration, final_duration, atempo = adjust_audio_length(assembled_audio, narration)
            scene_durations = [duration / atempo for duration in raw_durations]
            duration_sum = sum(scene_durations)
            if abs(duration_sum - final_duration) > 2:
                ratio = final_duration / duration_sum
                scene_durations = [duration * ratio for duration in scene_durations]
            ScenePlanner.set_timings(episode.scenes, scene_durations)
            logger.info("narration audio assembly completed", extra={"job_id": job_id, "stage": "narration", "event": "audio_assembly_completed", "duration_seconds": round(final_duration, 1), "elapsed_seconds": round(time.monotonic() - audio_started, 1)})
            self.db.update_job(job_id, duration_seconds=final_duration, stage="assets")

            # Stage 4: licensed footage is optional; title-card graphics are the default fallback.
            stage_started = time.monotonic()
            logger.info("asset stage started", extra={"job_id": job_id, "stage": "assets", "event": "stage_started", "scene_count": len(episode.scenes)})
            if self.settings.video_render_style in {"coded_editorial", "animated_2d", "cartoon_documentary"}:
                assets = []
                if self.settings.video_render_style == "animated_2d":
                    provider = "original SVG documentary graphics (stock providers disabled)"
                elif self.settings.video_render_style == "cartoon_documentary":
                    provider = "original Pillow 2D scene graph (stock providers disabled)"
                else:
                    provider = "original coded editorial graphics (stock providers disabled)"
            elif self.settings.stock_provider == "auto":
                # Preferred visual cascade: Pixabay moving footage, Unsplash
                # stills only for scenes without a clip, then original scene
                # artwork for any remaining gaps.
                assets = []
                # A resumed job may load scene paths from a prior manifest.
                # Rebuild assignments so rejected/stale clips cannot survive
                # into a later render after the relevance rules change.
                for scene in episode.scenes:
                    scene.asset_path = None
                    scene.attribution = None
                if self.settings.pixabay_api_key:
                    assets.extend(PixabayClient(self.settings).fetch(episode.scenes, work_dir))
                # Pixabay moving footage gets first refusal because its tag
                # relevance filter is stricter. Pexels fills only the gaps;
                # it never replaces a selected Pixabay clip.
                if self.settings.pexels_api_key:
                    assets.extend(PexelsClient(self.settings).fetch(episode.scenes, work_dir))
                if self.settings.unsplash_access_key:
                    assets.extend(UnsplashClient(self.settings).fetch_for_scenes(episode.scenes, work_dir))
                provider = "Pixabay video → Pexels video → Unsplash photo → original AppKit illustration"
            elif self.settings.stock_provider == "unsplash":
                assets = UnsplashClient(self.settings).fetch_for_scenes(episode.scenes, work_dir)
                provider = "Unsplash photos with original AppKit illustration fallback"
            elif self.settings.stock_provider == "pixabay":
                assets = PixabayClient(self.settings).fetch(episode.scenes, work_dir) if self.settings.pixabay_api_key else []
                provider = "Pixabay video with original AppKit illustration fallback"
            elif self.settings.stock_provider == "serpapi":
                assets = SerpApiImageClient(self.settings).fetch(episode.scenes, work_dir)
                provider = "SerpApi correlated Google Images with original illustration fallback"
            elif self.settings.stock_provider in {"pollinations", "pollination"}:
                assets = PollinationsImageClient(self.settings).fetch(episode.scenes, work_dir)
                provider = "Pollinations AI generated images with original illustration fallback"
            else:
                assets = self.stock.fetch(episode.scenes, work_dir)
                provider = "Pexels video with original AppKit illustration fallback" if self.settings.stock_provider == "pexels" else "original AppKit illustrations"

            stock_video_credits = [
                f"{item['provider']} video by {item.get('contributor', item.get('photographer', 'contributor'))}: "
                f"{item['source_url']} (license: {item['license_url']})"
                for item in assets
                if item.get("provider") in {"Pixabay", "Pexels"} and item.get("source_url") and item.get("license_url")
            ]
            photo_credits = [
                f"Photo by {item['photographer']} on Unsplash: {item['source_url']} "
                f"(photographer: {item['photographer_url']})"
                for item in assets
                if item.get("provider") == "Unsplash" and item.get("source_url") and item.get("photographer_url")
            ]
            for heading, credits in (("Stock video credits", stock_video_credits), ("Photo credits", photo_credits)):
                if credits:
                    credit_block = heading + ":\n" + "\n".join(credits)
                    if credit_block not in episode.description:
                        episode.description = episode.description.rstrip() + "\n\n" + credit_block
            safe_json_write(work_dir / "assets.json", {
                "provider": provider,
                "assets": assets,
                "fallback": "Original topic-specific AppKit illustration for any scene without downloaded media",
            })
            manual_assets = _local_visual_assets(work_dir, episode.scenes)
            if manual_assets:
                assets.extend(manual_assets)
                provider_manifest = {
                    "provider": "Curated job-local assets with provider-specific automatic fallback",
                    "assets": assets,
                }
                safe_json_write(work_dir / "assets.json", provider_manifest)
                visual_credits = [
                    f"{item['credit']}: {item['source_url']} (license: {item['license_url']})"
                    for item in manual_assets
                ]
                credit_block = "Additional visual credits:\n" + "\n".join(visual_credits)
                if credit_block not in episode.description:
                    episode.description = episode.description.rstrip() + "\n\n" + credit_block
            logger.info("asset stage completed", extra={"job_id": job_id, "stage": "assets", "event": "stage_completed", "asset_count": len(assets), "elapsed_seconds": round(time.monotonic() - stage_started, 1)})
            build_srt(episode.scenes, work_dir / "captions.srt")
            from .native_visuals import read_srt
            from .visual_director import build_visual_plan, write_visual_plan
            visual_plan_path = work_dir / "visual-plan.json"
            write_visual_plan(visual_plan_path, build_visual_plan(episode.scenes, read_srt(work_dir / "captions.srt")))
            safe_json_write(work_dir / "episode.json", episode.to_dict())
            video = work_dir / "episode.mp4"
            existing = self.db.get_job(job_id) or {}
            if existing.get("upload_session_url") and not video.is_file():
                raise RuntimeError("Upload is partially resumable but the source video file is missing; refusing to create another upload")
            if not _valid_video_file(video):
                if video.exists():
                    video.unlink()
                self.db.update_job(job_id, stage="render")
                stage_started = time.monotonic()
                logger.info("render stage started", extra={"job_id": job_id, "stage": "render", "event": "stage_started", "scene_count": len(episode.scenes), "render_style": self.settings.video_render_style})
                self.renderer.render(episode.scenes, narration, work_dir / "captions.srt", video, work_dir, job["category"], job_id=job_id)
                logger.info("render stage completed", extra={"job_id": job_id, "stage": "render", "event": "stage_completed", "elapsed_seconds": round(time.monotonic() - stage_started, 1), "bytes": video.stat().st_size})
            else:
                logger.info("render output reused", extra={"job_id": job_id, "stage": "render", "event": "render_reused", "bytes": video.stat().st_size})

            shorts_video: Path | None = None
            if self.settings.video_render_style in {"stickman_with_shorts", "editorial_with_shorts", "animated_2d"}:
                self.db.update_job(job_id, stage="shorts")
                shorts_video = work_dir / "episode-shorts.mp4"
                if shorts_video.is_file():
                    from .stickman import validate_short_video
                    try:
                        validate_short_video(shorts_video)
                    except RuntimeError:
                        shorts_video.unlink(missing_ok=True)
                if not shorts_video.is_file():
                    stage_started = time.monotonic()
                    logger.info("Shorts render started", extra={"job_id": job_id, "stage": "shorts", "event": "shorts_render_started"})
                    from .stickman import render_short
                    shorts_video = render_short(episode, self.tts, work_dir, job["category"])
                    logger.info("Shorts render completed", extra={"job_id": job_id, "stage": "shorts", "event": "shorts_render_completed", "elapsed_seconds": round(time.monotonic() - stage_started, 1), "bytes": shorts_video.stat().st_size})
                else:
                    logger.info("Shorts output reused", extra={"job_id": job_id, "stage": "shorts", "event": "shorts_render_reused", "bytes": shorts_video.stat().st_size})

            # Stage 5: all gates must pass before any YouTube API call.
            self.db.update_job(job_id, stage="quality")
            stage_started = time.monotonic()
            logger.info("quality checks started", extra={"job_id": job_id, "stage": "quality", "event": "stage_started"})
            sources = _load_sources(sources_path)
            checks = self.quality_gate.check(job, episode, sources, video, narration, work_dir / "captions.srt", thumbnail)
            checks_path = work_dir / "quality.json"
            if hasattr(self.quality_gate, "persist"):
                passed = self.quality_gate.persist(checks_path, checks)
            else:
                passed = all(check.passed for check in checks)
                safe_json_write(checks_path, {"passed": passed, "checks": [asdict(check) if hasattr(check, "__dataclass_fields__") else check for check in checks]})
            failed = [check.name for check in checks if not check.passed]
            logger.info("quality checks completed", extra={"job_id": job_id, "stage": "quality", "event": "stage_completed", "passed": passed, "failed_checks": failed, "elapsed_seconds": round(time.monotonic() - stage_started, 1)})
            if not passed:
                raise RuntimeError("Quality checks failed: " + ", ".join(failed))

            result: dict[str, Any] = {
                "topic": job["topic"], "category": job["category"], "title": episode.title,
                "script_words": len(episode.script.split()), "duration_seconds": final_duration,
                "narration_source_seconds": raw_duration, "narration_atempo": atempo,
                "video": str(video), "render_style": self.settings.video_render_style,
                "thumbnail": str(thumbnail), "citations": str(work_dir / "citations.md"),
                "visual_plan": str(work_dir / "visual-plan.json"),
                "assets": str(work_dir / "assets.json"), "quality": str(checks_path),
                "sha256": sha256_file(video),
            }
            if shorts_video:
                result["shorts_video"] = str(shorts_video)
                result["shorts_publishing"] = "waiting for full video upload"
            if dry_run:
                self.db.update_job(job_id, status="completed_dry_run", stage="complete", output_path=str(video), result_json=json.dumps(result))
                logger.info("job completed", extra={"job_id": job_id, "stage": "complete", "event": "job_completed", "status": "completed_dry_run", "bytes": video.stat().st_size})
                return self.db.get_job(job_id) or {}

            publish_config = publish_configuration(self.settings, self.db)
            if auto_publish and publish_config["effective_enabled"]:
                self.db.update_job(job_id, stage="upload")
                uploader = self.uploader or create_upload_client(self.settings, self.db)
                video_id = uploader.upload(job_id, video, thumbnail, episode, schedule=True)
                result["video_id"] = video_id
                result["publish_at"] = next_publish_time(self.settings, self.db)
                status = "scheduled"
                self.db.update_job(job_id, status="scheduled", stage="complete", output_path=str(video), video_id=video_id, upload_state="scheduled", result_json=json.dumps(result))
                if shorts_video:
                    try:
                        from .shorts_publish import schedule_short
                        short_job = schedule_short(
                            self.settings,
                            self.db,
                            job,
                            episode,
                            video_id,
                            shorts_video,
                            thumbnail,
                            sources,
                            uploader,
                        )
                        result["shorts_publishing"] = "scheduled"
                        result["shorts_job_id"] = short_job.get("id")
                        result["shorts_video_id"] = short_job.get("video_id")
                        try:
                            short_result = json.loads(short_job.get("result_json") or "{}")
                            result["shorts_publish_at"] = short_result.get("publish_at")
                        except json.JSONDecodeError:
                            pass
                    except Exception as short_exc:
                        result["shorts_publishing"] = "failed; retry the separate Short job"
                        result["shorts_schedule_error"] = f"{type(short_exc).__name__}: {str(short_exc)[:800]}"
                        logger.exception("Short upload failed after full video was scheduled", extra={"job_id": job_id, "stage": "shorts", "event": "shorts_schedule_failed"})
                    self.db.update_job(job_id, result_json=json.dumps(result))
            else:
                status = "ready" if not auto_publish else "publish_blocked"
                result["publishing"] = "disabled; video remains local" if status == "ready" else "blocked by explicit publishing gates; video remains local"
                self.db.update_job(job_id, status=status, stage="complete", output_path=str(video), result_json=json.dumps(result))
            logger.info("job completed", extra={"job_id": job_id, "stage": "complete", "event": "job_completed", "status": status, "bytes": video.stat().st_size})
            return self.db.get_job(job_id) or {}
        except Exception as exc:
            safe_error = f"{type(exc).__name__}: {str(exc)[:1500]}"
            self.db.update_job(job_id, status="failed", stage=(self.db.get_job(job_id) or {}).get("stage", "failed"), error=safe_error)
            logger.exception("job failed", extra={"job_id": job_id, "stage": (self.db.get_job(job_id) or {}).get("stage"), "event": "job_failed"})
            send_failure_alert(self.settings, f"MysteryMind job failed: {job_id}", safe_error)
            raise

    def _preflight(self) -> None:
        free_gb = shutil.disk_usage(self.settings.root).free / (1024**3)
        if free_gb < self.settings.min_free_disk_gb:
            raise RuntimeError(f"Only {free_gb:.1f} GB free; minimum configured before generation is {self.settings.min_free_disk_gb:.1f} GB")
        if isinstance(self.script_generator, ScriptGenerator):
            self.script_generator.llm.ensure_model()
        for binary in ("ffmpeg", "ffprobe"):
            if not shutil.which(binary):
                raise RuntimeError(f"Required executable {binary} is missing; install it locally and rerun the doctor")
