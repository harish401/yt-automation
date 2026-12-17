from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.parse
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .db import Database
from .models import Episode, Source
from .utils import word_count
from .tts import probe_duration


@dataclass
class QualityCheck:
    name: str
    passed: bool
    detail: str


def pacific_date() -> str:
    return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


class QualityGate:
    def __init__(self, db: Database, *, daily_upload_limit: int = 100, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe"):
        self.db = db
        self.daily_upload_limit = daily_upload_limit
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe

    def check(self, job: dict, episode: Episode, sources: list[Source], video: Path, audio: Path, captions: Path, thumbnail: Path) -> list[QualityCheck]:
        smoke = os.getenv("MYSTERYMIND_SMOKE_TEST", "").lower() in {"1", "true", "yes"}
        min_words = 250 if smoke else 650
        max_words = 500 if smoke else 1100
        min_duration = 90 if smoke else 240
        max_duration = 180 if smoke else 600
        checks = [
            QualityCheck("script_word_count", min_words <= word_count(episode.script) <= max_words, f"{word_count(episode.script)} words (required {min_words}-{max_words})"),
            QualityCheck("metadata", 12 <= len(episode.title) <= 100 and len(episode.description.encode("utf-8")) <= 5000 and 1 <= len(episode.tags) <= 15 and sum(map(len, episode.tags)) + len(episode.tags) <= 500, "title, description (UTF-8 bytes), and tag limits"),
            QualityCheck("source_references", self._sources_ok(sources, episode), f"{len(sources)} sources; at least two distinct, non-encyclopedia sources and one scholarly source must support claims"),
            QualityCheck("topic_duplicate", self._topic_unique(job), "topic is registered once for this job"),
            QualityCheck("upload_quota", self.db.quota_calls(pacific_date()) < self.daily_upload_limit, f"local videos.insert attempts: {self.db.quota_calls(pacific_date())}/{self.daily_upload_limit} for {pacific_date()} PT"),
            QualityCheck("captions_file", captions.is_file() and captions.stat().st_size > 50 and "-->" in captions.read_text(encoding="utf-8"), "SRT subtitle file exists and has cues"),
            QualityCheck("thumbnail", thumbnail.is_file() and thumbnail.stat().st_size > 1000 and self._thumbnail_ok(thumbnail), "1280x720 JPEG thumbnail exists"),
        ]
        try:
            info = self._probe(video)
            duration = float(info.get("format", {}).get("duration", 0))
            streams = info.get("streams", [])
            video_stream = next((item for item in streams if item.get("codec_type") == "video"), {})
            audio_stream = next((item for item in streams if item.get("codec_type") == "audio"), {})
            dimensions_ok = video_stream.get("width") == 1920 and video_stream.get("height") == 1080
            fps_ok = video_stream.get("avg_frame_rate") in {"30/1", "30/1", "30000/1001"}
            codec_ok = video_stream.get("codec_name") == "h264" and audio_stream.get("codec_name") == "aac"
            checks.extend([
                QualityCheck("media_probe", True, "ffprobe recognized the final MP4"),
                QualityCheck("duration", min_duration <= duration <= max_duration, f"{duration:.2f}s (accepted {min_duration}-{max_duration}s)"),
                QualityCheck("video_format", dimensions_ok and fps_ok and codec_ok, f"{video_stream.get('codec_name')} {video_stream.get('width')}x{video_stream.get('height')} at {video_stream.get('avg_frame_rate')}; audio {audio_stream.get('codec_name') or 'missing'}"),
                QualityCheck("audio_present", bool(audio_stream) and audio.is_file() and probe_duration(audio, self.ffprobe) >= min_duration, "complete narration audio stream present"),
                QualityCheck("black_frames", self._no_long_black(video), "blackdetect found no sustained all-black intervals"),
            ])
        except (OSError, RuntimeError, ValueError, KeyError, json.JSONDecodeError) as exc:
            checks.append(QualityCheck("media_probe", False, str(exc)[:500]))
        return checks

    def _sources_ok(self, sources: list[Source], episode: Episode) -> bool:
        known = {source.source_id for source in sources}
        scholarly = {source.source_id for source in sources if source.source_type == "scholarly"}
        independent = {source.source_id for source in sources if source.source_type != "encyclopedia"}
        referenced = {source_id for claim in episode.claims for source_id in claim.get("source_ids", []) if source_id in known}
        audited = all(claim.get("audit_status") in {"supported", "partially_supported"} and claim.get("audit_source_ids") for claim in episode.claims)
        unique_urls = {source.url for source in sources if source.source_type != "encyclopedia"}
        return audited and len(unique_urls) >= 2 and len(referenced & independent) >= 2 and bool(referenced & scholarly)

    def _topic_unique(self, job: dict) -> bool:
        with self.db.connection() as conn:
            rows = conn.execute("SELECT COUNT(*) FROM jobs WHERE topic=?", (job["topic"],)).fetchone()
            return bool(rows and rows[0] == 1)

    def _probe(self, video: Path) -> dict:
        if not video.is_file() or video.stat().st_size < 100_000:
            raise RuntimeError("Final video is missing or unexpectedly small")
        result = subprocess.run([self.ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)], capture_output=True, text=True, timeout=30, check=False)
        if result.returncode:
            raise RuntimeError(f"ffprobe rejected final MP4: {result.stderr[-500:]}")
        return json.loads(result.stdout)

    def _thumbnail_ok(self, thumbnail: Path) -> bool:
        result = subprocess.run([self.ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(thumbnail)], capture_output=True, text=True, timeout=10, check=False)
        if result.returncode:
            return False
        try:
            stream = json.loads(result.stdout)["streams"][0]
            return stream.get("width") == 1280 and stream.get("height") == 720
        except (KeyError, IndexError, TypeError, json.JSONDecodeError):
            return False

    def _no_long_black(self, video: Path) -> bool:
        result = subprocess.run(
            [self.ffmpeg, "-hide_banner", "-i", str(video), "-vf", "blackdetect=d=0.25:pix_th=0.10:pic_th=0.98", "-an", "-f", "null", "-"],
            capture_output=True, text=True, timeout=1800, check=False,
        )
        if result.returncode:
            raise RuntimeError(f"black frame scan failed: {result.stderr[-500:]}")
        if "black_start:" not in result.stderr:
            return True
        # Editorial motion graphics intentionally use charcoal backgrounds.
        # Recheck with a near-pure-black threshold so a dark designed panel is
        # not mistaken for an empty/blank frame.
        dark_result = subprocess.run(
            [self.ffmpeg, "-hide_banner", "-i", str(video), "-vf", "blackdetect=d=0.25:pix_th=0.01:pic_th=0.999", "-an", "-f", "null", "-"],
            capture_output=True, text=True, timeout=1800, check=False,
        )
        if dark_result.returncode:
            raise RuntimeError(f"black frame recheck failed: {dark_result.stderr[-500:]}")
        return "black_start:" not in dark_result.stderr

    @staticmethod
    def persist(path: Path, checks: list[QualityCheck]) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"passed": all(check.passed for check in checks), "checks": [asdict(check) for check in checks]}, indent=2) + "\n", encoding="utf-8")
        path.chmod(0o600)
        return all(check.passed for check in checks)
