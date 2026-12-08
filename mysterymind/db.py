from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .utils import utc_now


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS topics (
  topic_key TEXT PRIMARY KEY,
  topic TEXT NOT NULL,
  category TEXT NOT NULL,
  origin TEXT NOT NULL DEFAULT 'bank',
  created_at TEXT NOT NULL,
  job_id TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  day_key TEXT UNIQUE,
  topic TEXT NOT NULL,
  category TEXT NOT NULL,
  status TEXT NOT NULL,
  stage TEXT NOT NULL DEFAULT 'queued',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  output_path TEXT,
  video_id TEXT,
  upload_state TEXT NOT NULL DEFAULT 'not_started',
  upload_privacy_status TEXT NOT NULL DEFAULT 'private',
  upload_session_url TEXT,
  upload_bytes INTEGER NOT NULL DEFAULT 0,
  duration_seconds REAL,
  result_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS jobs_status_updated ON jobs(status, updated_at DESC);
CREATE TABLE IF NOT EXISTS sources (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  source_id TEXT NOT NULL,
  title TEXT NOT NULL,
  url TEXT NOT NULL,
  publisher TEXT NOT NULL,
  retrieved_at TEXT NOT NULL,
  source_type TEXT NOT NULL,
  summary TEXT NOT NULL,
  attribution_json TEXT,
  PRIMARY KEY(job_id, source_id)
);
CREATE TABLE IF NOT EXISTS app_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quota_usage (
  day_key TEXT PRIMARY KEY,
  videos_insert_calls INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        conn = self.connect()
        try:
            conn.executescript(SCHEMA)
        finally:
            conn.close()

    def list_topics(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM topics ORDER BY created_at")]

    def used_topic_keys(self) -> set[str]:
        with self.connection() as conn:
            return {row[0] for row in conn.execute("SELECT topic_key FROM topics")}

    def category_counts(self) -> dict[str, int]:
        with self.connection() as conn:
            rows = conn.execute("SELECT category, COUNT(*) AS n FROM topics GROUP BY category")
            return {row["category"]: row["n"] for row in rows}

    def create_job(self, *, job_id: str, day_key: str, topic: str, topic_key: str, category: str, origin: str) -> tuple[dict[str, Any], bool]:
        now = utc_now()
        with self.transaction() as conn:
            existing = conn.execute(
                "SELECT j.*, COALESCE(t.origin, 'bank') AS origin FROM jobs j "
                "LEFT JOIN topics t ON t.job_id=j.id WHERE j.day_key=?", (day_key,),
            ).fetchone()
            if existing:
                return dict(existing), False
            if conn.execute("SELECT 1 FROM topics WHERE topic_key=?", (topic_key,)).fetchone():
                raise ValueError("Topic has already been used")
            conn.execute(
                "INSERT INTO jobs(id,day_key,topic,category,status,stage,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                (job_id, day_key, topic, category, "queued", "queued", now, now),
            )
            conn.execute(
                "INSERT INTO topics(topic_key,topic,category,origin,created_at,job_id) VALUES(?,?,?,?,?,?)",
                (topic_key, topic, category, origin, now, job_id),
            )
            row = conn.execute(
                "SELECT j.*, COALESCE(t.origin, 'bank') AS origin FROM jobs j "
                "LEFT JOIN topics t ON t.job_id=j.id WHERE j.id=?", (job_id,),
            ).fetchone()
            return dict(row), True

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT j.*, COALESCE(t.origin, 'bank') AS origin FROM jobs j "
                "LEFT JOIN topics t ON t.job_id=j.id WHERE j.id=?", (job_id,),
            ).fetchone()
            return dict(row) if row else None

    def get_job_for_day(self, day_key: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT j.*, COALESCE(t.origin, 'bank') AS origin FROM jobs j "
                "LEFT JOIN topics t ON t.job_id=j.id WHERE j.day_key=?", (day_key,),
            ).fetchone()
            return dict(row) if row else None

    def recent_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT j.*, COALESCE(t.origin, 'bank') AS origin FROM jobs j "
                "LEFT JOIN topics t ON t.job_id=j.id ORDER BY j.created_at DESC LIMIT ?", (limit,),
            )]

    def update_job(self, job_id: str, **fields: Any) -> None:
        allowed = {"status", "stage", "updated_at", "attempts", "error", "output_path", "video_id", "upload_state", "upload_privacy_status", "upload_session_url", "upload_bytes", "duration_seconds", "result_json"}
        if fields.keys() - allowed:
            raise ValueError("Invalid job update field")
        if not fields:
            return
        fields.setdefault("updated_at", utc_now())
        columns = ", ".join(f"{key}=?" for key in fields)
        values = list(fields.values()) + [job_id]
        with self.transaction() as conn:
            conn.execute(f"UPDATE jobs SET {columns} WHERE id=?", values)

    def add_sources(self, job_id: str, sources: list[dict[str, Any]]) -> None:
        with self.transaction() as conn:
            for source in sources:
                conn.execute(
                    "INSERT OR REPLACE INTO sources(job_id,source_id,title,url,publisher,retrieved_at,source_type,summary,attribution_json) VALUES(?,?,?,?,?,?,?,?,?)",
                    (job_id, source["source_id"], source["title"], source["url"], source["publisher"], source["retrieved_at"], source["source_type"], source["summary"], json.dumps(source.get("attribution")) if source.get("attribution") else None),
                )

    def get_sources(self, job_id: str) -> list[dict[str, Any]]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM sources WHERE job_id=? ORDER BY source_id", (job_id,))]

    def set_setting(self, key: str, value: str) -> None:
        with self.transaction() as conn:
            conn.execute("INSERT INTO app_settings(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at", (key, value, utc_now()))

    def get_settings(self) -> dict[str, str]:
        with self.connection() as conn:
            return {row["key"]: row["value"] for row in conn.execute("SELECT * FROM app_settings")}

    def quota_calls(self, day_key: str) -> int:
        with self.connection() as conn:
            row = conn.execute("SELECT videos_insert_calls FROM quota_usage WHERE day_key=?", (day_key,)).fetchone()
            return int(row[0]) if row else 0

    def reserve_upload_call(self, day_key: str, limit: int) -> int:
        """Count a videos.insert session initiation before network I/O, avoiding optimistic quota races."""
        with self.transaction() as conn:
            row = conn.execute("SELECT videos_insert_calls FROM quota_usage WHERE day_key=?", (day_key,)).fetchone()
            current = int(row[0]) if row else 0
            if current >= limit:
                raise RuntimeError(f"Local YouTube videos.insert quota guard reached {current}/{limit} for {day_key} Pacific Time")
            updated = current + 1
            conn.execute("INSERT INTO quota_usage(day_key,videos_insert_calls,updated_at) VALUES(?,?,?) ON CONFLICT(day_key) DO UPDATE SET videos_insert_calls=excluded.videos_insert_calls,updated_at=excluded.updated_at", (day_key, updated, utc_now()))
            return updated
