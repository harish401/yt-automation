from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from .config import Settings
from .db import Database
from .pipeline import _load_episode, _load_sources
from .quality import QualityGate
from .rendering import FFmpegRenderer
from .stock_assets import PexelsClient
from .pixabay import PixabayClient
from .subtitles import build_srt
from .unsplash import UnsplashClient
from .utils import safe_json_write


def refresh_job_visuals(settings: Settings, db: Database, job_id: str) -> dict:
    """Re-render a completed local job's visuals without repeating research or narration."""
    job = db.get_job(job_id)
    if not job:
        raise ValueError(f"Unknown job id {job_id}")
    if job["status"] not in {"completed_dry_run", "ready", "publish_blocked", "failed"}:
        raise RuntimeError(f"Job status {job['status']} cannot be visually refreshed safely")
    if job.get("video_id"):
        raise RuntimeError("This job already has a YouTube video ID; refreshing the local MP4 would leave YouTube unchanged")
    if not job.get("output_path"):
        raise RuntimeError("Job has no final video output")

    final_video = Path(job["output_path"]).resolve()
    output_root = settings.output_dir.resolve()
    if not final_video.is_relative_to(output_root) or not final_video.is_file():
        raise RuntimeError("Job video is missing or outside the configured output directory")
    work_dir = final_video.parent
    episode_path = work_dir / "episode.json"
    episode = _load_episode(episode_path)
    sources = _load_sources(work_dir / "research.json")
    audio = work_dir / "audio" / "narration.wav"
    captions = work_dir / "captions.srt"
    thumbnail = work_dir / "thumbnail.jpg"
    build_srt(episode.scenes, captions)

    if settings.stock_provider == "unsplash":
        manifest = UnsplashClient(settings).select_for_scenes(episode.scenes, work_dir)
        if manifest:
            credits = [
                f"Photo by {scene.attribution['photographer']} on Unsplash: "
                f"{scene.attribution['source_url']} (photographer: {scene.attribution['photographer_url']})"
                for scene in episode.scenes
                if scene.attribution and scene.attribution.get("provider") == "Unsplash"
            ]
            episode.description = episode.description.rstrip() + "\n\nPhoto credits:\n" + "\n".join(credits)
    elif settings.stock_provider == "pixabay":
        manifest = PixabayClient(settings).fetch(episode.scenes, work_dir)
        credits = [
            f"Pixabay video by {item.get('contributor', 'Pixabay contributor')}: "
            f"{item['source_url']} (license: {item['license_url']})"
            for item in manifest if item.get("source_url") and item.get("license_url")
        ]
        if credits:
            episode.description = episode.description.rstrip() + "\n\nStock video credits:\n" + "\n".join(credits)
    else:
        manifest = PexelsClient(settings).fetch(episode.scenes, work_dir)
    refreshed_video = work_dir / "episode-visual-refresh.mp4"
    FFmpegRenderer().render(episode.scenes, audio, captions, refreshed_video, work_dir, job["category"], job_id=job_id)
    gate = QualityGate(db, daily_upload_limit=int(os.getenv("YOUTUBE_DAILY_UPLOAD_LIMIT", "100")))
    checks = gate.check(job, episode, sources, refreshed_video, audio, captions, thumbnail)
    report_path = work_dir / "quality-visual-refresh.json"
    if not gate.persist(report_path, checks):
        raise RuntimeError(f"Visual refresh failed quality checks; existing video kept. Review {report_path}")

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = work_dir / f"episode-before-visual-refresh-{timestamp}.mp4"
    suffix = 1
    while backup.exists():
        backup = work_dir / f"episode-before-visual-refresh-{timestamp}-{suffix}.mp4"
        suffix += 1
    old_episode = episode_path.read_bytes()
    os.replace(final_video, backup)
    try:
        os.replace(refreshed_video, final_video)
        safe_json_write(episode_path, episode.to_dict())
        os.replace(report_path, work_dir / "quality.json")
    except OSError:
        if final_video.exists() and backup.exists():
            failed_render = work_dir / "episode-visual-refresh-failed.mp4"
            os.replace(final_video, failed_render)
        if backup.exists():
            os.replace(backup, final_video)
        try:
            episode_path.write_bytes(old_episode)
            episode_path.chmod(0o600)
        except OSError:
            pass
        raise

    return {
        "job_id": job_id,
        "video": str(final_video),
        "backup": str(backup),
        "stock_clips": len(manifest),
        "stock_provider": settings.stock_provider if manifest else "original_graphics",
        "quality_passed": True,
    }
