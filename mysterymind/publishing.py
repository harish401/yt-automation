from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .config import Settings
from .db import Database


def publish_configuration(settings: Settings, db: Database) -> dict[str, object]:
    saved = db.get_settings()
    enabled = saved.get("auto_publish_enabled", str(settings.auto_schedule_publish).lower()) == "true"
    confirmed_channel = saved.get("confirmed_channel", "")
    confirmed = bool(confirmed_channel) or settings.channel_confirmed
    publish_time = saved.get("publish_time", settings.publish_time)
    return {
        "upload_enabled": settings.youtube_upload_enabled,
        "auto_publish_enabled": enabled,
        "channel_confirmed": confirmed,
        "confirmed_channel": confirmed_channel or ("confirmed in local environment" if settings.channel_confirmed else ""),
        "publish_time": publish_time,
        "short_publish_time": saved.get("short_publish_time", settings.short_publish_time),
        "timezone": settings.timezone,
        "effective_enabled": settings.youtube_upload_enabled and enabled and confirmed,
    }


def next_publish_time(settings: Settings, db: Database, *, asset_kind: str = "video") -> str:
    if asset_kind not in {"video", "short"}:
        raise ValueError("asset_kind must be video or short")
    config = publish_configuration(settings, db)
    value = str(config["short_publish_time"] if asset_kind == "short" else config["publish_time"])
    try:
        hour, minute = (int(part) for part in value.split(":"))
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError
    except ValueError as exc:
        raise ValueError("Publishing time must use HH:MM") from exc
    zone = ZoneInfo(settings.timezone)
    current = datetime.now(zone)
    candidate = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= current + timedelta(minutes=20):
        candidate += timedelta(days=1)

    # Reserve one daily slot per format. A full episode can release at 08:00
    # while its standalone Short releases at 18:00 on the same date.
    occupied_dates: set[str] = set()
    for job in db.recent_jobs(1000):
        if job.get("status") != "scheduled":
            continue
        try:
            result = json.loads(job.get("result_json") or "{}")
            scheduled_kind = result.get("asset_kind", "video")
            if scheduled_kind != asset_kind:
                continue
            publish_at = result.get("publish_at")
            if isinstance(publish_at, str):
                scheduled = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
                occupied_dates.add(scheduled.astimezone(zone).date().isoformat())
        except (ValueError, TypeError, json.JSONDecodeError):
            continue
    while candidate.date().isoformat() in occupied_dates:
        candidate += timedelta(days=1)
    return candidate.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds").replace("+00:00", "Z")
