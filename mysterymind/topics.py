from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Callable

from .config import Settings
from .db import Database
from .models import Topic
from .utils import normalize_key


class TopicSelector:
    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db
        try:
            data = json.loads(settings.topics_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Cannot read topic bank at {settings.topics_file}: {exc}") from exc
        if not isinstance(data, dict) or not data:
            raise RuntimeError("Topic bank must be a JSON object from categories to topic lists")
        self.bank = {str(category): [str(topic).strip() for topic in topics if str(topic).strip()] for category, topics in data.items()}

    def choose(
        self,
        topic_generator: Callable[[str, set[str]], str] | None = None,
        preferred_topic: Topic | None = None,
    ) -> Topic:
        used = self.db.used_topic_keys()
        if preferred_topic and normalize_key(preferred_topic.title) not in used:
            return preferred_topic
        counts = self.db.category_counts()
        candidates: list[tuple[int, str, str]] = []
        for category, titles in self.bank.items():
            for title in titles:
                if normalize_key(title) not in used:
                    candidates.append((counts.get(category, 0), category, title))
        if candidates:
            least_used = min(item[0] for item in candidates)
            same_band = sorted(item for item in candidates if item[0] == least_used)
            _, category, title = same_band[0]
            return Topic(title=title, category=category, source="bank")

        if not topic_generator:
            raise RuntimeError("Topic bank is exhausted. Add topics to config/topics.json or enable local model topic generation.")
        categories = sorted(self.bank)
        for category in categories:
            for _ in range(5):
                title = topic_generator(category, used).strip()
                key = normalize_key(title)
                if len(title) >= 12 and key and key not in used:
                    return Topic(title=title, category=category, source="ollama")
        raise RuntimeError("Local model did not propose a new topic after 5 attempts")


def today_key(timezone_name: str) -> str:
    return datetime.now(ZoneInfo(timezone_name)).date().isoformat()


def get_or_create_daily_job(
    settings: Settings,
    db: Database,
    topic_generator: Callable[[str, set[str]], str] | None = None,
    preferred_topic: Topic | None = None,
    *,
    day_key: str | None = None,
) -> tuple[dict, bool]:
    day_key = day_key or today_key(settings.timezone)
    existing = db.get_job_for_day(day_key)
    if existing:
        return existing, False
    topic = TopicSelector(settings, db).choose(topic_generator, preferred_topic)
    return db.create_job(
        job_id=str(uuid.uuid4()), day_key=day_key, topic=topic.title,
        topic_key=normalize_key(topic.title), category=topic.category, origin=topic.source,
    )
