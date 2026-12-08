from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from .config import Settings
from .db import Database
from .models import Episode, Scene, Source
from .publishing import next_publish_time
from .quality import QualityCheck, QualityGate
from .stickman import validate_short_video
from .topics import normalize_key
from .tts import probe_duration
from .utils import safe_json_write


def _load_episode(path: Path) -> Episode:
    data = json.loads(path.read_text(encoding="utf-8"))
    scenes = [Scene(**item) for item in data.pop("scenes")]
    return Episode(scenes=scenes, **data)


def _safe_output_path(value: str, settings: Settings) -> Path:
    path = Path(value).resolve()
    if not path.is_relative_to(settings.output_dir.resolve()) or not path.is_file():
        raise RuntimeError("Short upload artifact is missing or outside the configured output directory")
    return path


def _short_episode(parent: Episode, video_id: str, sources: list[Source], short_dir: Path) -> Episode:
    script_path = short_dir / "script.txt"
    manifest_path = short_dir / "manifest.json"
    if not script_path.is_file() or not manifest_path.is_file():
        raise RuntimeError("Short script or source manifest is missing")
    script = script_path.read_text(encoding="utf-8").strip()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source_ids = [str(item) for item in manifest.get("source_ids", []) if isinstance(item, str)]
    source_map = {item.source_id: item for item in sources}
    if not script or not source_ids or not set(source_ids).issubset(source_map):
        raise RuntimeError("Short narration must retain at least one valid source from the audited episode")

    suffix = " #Shorts"
    short_title = parent.title[: 100 - len(suffix)].rstrip() + suffix
    source_lines = [f"{source_map[key].title}: {source_map[key].url}" for key in source_ids[:6]]
    description_parts: list[str] = []
    if video_id:
        description_parts.append(f"Watch the full video: https://www.youtube.com/watch?v={video_id}")
    if source_lines:
        description_parts.append("Sources:\n" + "\n".join(source_lines))
    if parent.description:
        description_parts.append(parent.description)
    description = "\n\n".join(description_parts)[:5000]
    tags = list(dict.fromkeys([*parent.tags, "Shorts"]))[:15]
    claims = [
        claim for claim in parent.claims
        if set(claim.get("source_ids", [])) & set(source_ids)
    ]
    try:
        duration = float(manifest.get("duration_seconds", 30.0))
    except (TypeError, ValueError):
        duration = 30.0
    scene = Scene(
        heading=parent.title,
        narration=script,
        visual_prompt="Original hand-drawn stickman infographic recap",
        search_terms="",
        source_ids=source_ids,
        start=0.0,
        end=duration,
    )
    return Episode(
        title=short_title,
        description=description,
        tags=tags,
        category_id=parent.category_id,
        script=script,
        scenes=[scene],
        claims=claims,
        uncertainty_notes=parent.uncertainty_notes,
    )


def _short_quality(
    episode: Episode,
    video: Path,
    short_dir: Path,
    sources: list[Source],
) -> list[QualityCheck]:
    known = {source.source_id for source in sources}
    source_ids = set(episode.scenes[0].source_ids)
    narration = short_dir / "narration.wav"
    captions = short_dir / "captions.srt"
    try:
        duration = validate_short_video(video)
        video_ok = True
        video_detail = f"H.264/AAC 1080x1920 at 30 fps, {duration:.2f}s"
    except RuntimeError as exc:
        video_ok = False
        video_detail = str(exc)[:400]
    try:
        audio_duration = probe_duration(narration)
        audio_ok = 29.5 <= audio_duration <= 60.5
    except (OSError, RuntimeError, ValueError):
        audio_duration = 0.0
        audio_ok = False
    caption_ok = captions.is_file() and captions.stat().st_size > 50 and "-->" in captions.read_text(encoding="utf-8")
    title_ok = 12 <= len(episode.title) <= 100
    description_ok = len(episode.description.encode("utf-8")) <= 5000
    tags_ok = 1 <= len(episode.tags) <= 15 and sum(map(len, episode.tags)) + len(episode.tags) <= 500
    return [
        QualityCheck("short_script", 65 <= len(episode.script.split()) <= 115, f"{len(episode.script.split())} words; one complete, source-audited fact scene"),
        QualityCheck("metadata", title_ok and description_ok and tags_ok, "Short title, description, and tags fit YouTube limits"),
        QualityCheck("source_references", bool(source_ids) and source_ids.issubset(known), f"{len(source_ids)} source IDs resolve to the episode research"),
        QualityCheck("captions_file", caption_ok, "Burned-in captions and matching SRT exist"),
        QualityCheck("narration_audio", audio_ok, f"AAC narration duration {audio_duration:.2f}s (30-60s Short)"),
        QualityCheck("media_probe", video_ok, video_detail),
    ]


def _write_short_job(
    settings: Settings,
    db: Database,
    parent_job: dict[str, Any],
    parent_episode: Episode,
    full_video_id: str,
    short_video: Path,
    thumbnail: Path,
    sources: list[Source],
) -> tuple[dict[str, Any], Path, Episode, dict[str, Any]]:
    short_day_key = f"{parent_job['day_key']}-short"
    short_topic = f"Short: {parent_job['topic']}"
    short_job, _ = db.create_job(
        job_id=str(uuid.uuid4()),
        day_key=short_day_key,
        topic=short_topic,
        topic_key=normalize_key(short_topic),
        category=parent_job["category"],
        origin="shorts",
    )
    short_work_dir = settings.output_dir / short_day_key[:7] / f"{short_day_key}_{short_job['id']}"
    short_work_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    short_dir = short_video.parent / "shorts"
    short_episode = _short_episode(parent_episode, full_video_id, sources, short_dir)
    episode_path = short_work_dir / "episode.json"
    safe_json_write(episode_path, short_episode.to_dict())
    checks = _short_quality(short_episode, short_video, short_dir, sources)
    quality_path = short_work_dir / "quality.json"
    passed = QualityGate.persist(quality_path, checks)
    if not passed:
        raise RuntimeError("Short quality checks failed: " + ", ".join(check.name for check in checks if not check.passed))
    result = {
        "asset_kind": "short",
        "source_job_id": parent_job["id"],
        "source_video_id": full_video_id,
        "shorts_video": str(short_video.resolve()),
        "thumbnail": str(thumbnail.resolve()),
        "episode_json": str(episode_path.resolve()),
        "quality": str(quality_path.resolve()),
    }
    safe_json_write(short_work_dir / "manifest.json", result)
    db.update_job(
        short_job["id"],
        status="ready",
        stage="upload",
        output_path=str(short_video.resolve()),
        duration_seconds=probe_duration(short_dir / "narration.wav"),
        result_json=json.dumps(result),
    )
    return db.get_job(short_job["id"]) or short_job, short_work_dir, short_episode, result


def _upload_short_job(settings: Settings, db: Database, job: dict[str, Any], uploader, *, schedule: bool) -> dict[str, Any]:
    try:
        result = json.loads(job.get("result_json") or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("Short upload metadata is unreadable") from exc
    if result.get("asset_kind") != "short":
        raise RuntimeError("Job is not a separate Shorts upload")
    video = _safe_output_path(str(result.get("shorts_video") or job.get("output_path") or ""), settings)
    thumbnail = _safe_output_path(str(result.get("thumbnail") or ""), settings)
    episode_path = _safe_output_path(str(result.get("episode_json") or ""), settings)
    quality_path = _safe_output_path(str(result.get("quality") or ""), settings)
    if not json.loads(quality_path.read_text(encoding="utf-8")).get("passed"):
        raise RuntimeError("Short quality report must pass before YouTube upload")
    episode = _load_episode(episode_path)
    if not result.get("publish_at"):
        result["publish_at"] = next_publish_time(settings, db, asset_kind="short")
        db.update_job(job["id"], result_json=json.dumps(result), status="ready", stage="upload")
    db.update_job(job["id"], status="running", stage="upload")
    video_id = uploader.upload(job["id"], video, thumbnail, episode, schedule=schedule, set_thumbnail=False)
    result.update({"video_id": video_id, "youtube_upload": "scheduled" if schedule else "uploaded_private"})
    status = "scheduled" if schedule else "private_uploaded"
    db.update_job(
        job["id"],
        status=status,
        stage="complete",
        output_path=str(video),
        video_id=video_id,
        upload_state=status,
        result_json=json.dumps(result),
    )
    return db.get_job(job["id"]) or {}


def schedule_short(
    settings: Settings,
    db: Database,
    parent_job: dict[str, Any],
    parent_episode: Episode,
    full_video_id: str,
    short_video: Path,
    thumbnail: Path,
    sources: list[Source],
    uploader,
) -> dict[str, Any]:
    job, _, _, _ = _write_short_job(settings, db, parent_job, parent_episode, full_video_id, short_video, thumbnail, sources)
    if job.get("status") == "scheduled" and job.get("video_id"):
        return job
    try:
        return _upload_short_job(settings, db, job, uploader, schedule=True)
    except Exception as exc:
        db.update_job(job["id"], status="failed", stage="upload", error=f"{type(exc).__name__}: {str(exc)[:1200]}")
        raise


def resume_short_upload(settings: Settings, db: Database, job: dict[str, Any], uploader) -> dict[str, Any]:
    if job.get("status") == "scheduled" and job.get("video_id"):
        return job
    try:
        return _upload_short_job(settings, db, job, uploader, schedule=True)
    except Exception as exc:
        db.update_job(job["id"], status="failed", stage="upload", error=f"{type(exc).__name__}: {str(exc)[:1200]}")
        raise
