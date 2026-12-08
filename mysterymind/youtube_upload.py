from __future__ import annotations

import json
import fcntl
import logging
import mimetypes
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode, urlparse
from zoneinfo import ZoneInfo

from .config import Settings
from .db import Database
from .models import Episode
from .publishing import next_publish_time, publish_configuration
from .quality import pacific_date

# A channel identity check is required before an upload.  The broader scope is
# intentional: youtube.upload alone cannot call channels.list or safely verify
# that a token belongs to the intended channel.
YOUTUBE_SCOPE = "https://www.googleapis.com/auth/youtube"
UPLOAD_START = "https://www.googleapis.com/upload/youtube/v3/videos"
CHUNK_SIZE = 8 * 1024 * 1024
logger = logging.getLogger("mysterymind.youtube_upload")


def next_publish_at(timezone_name: str, hhmm: str, *, now: datetime | None = None) -> str:
    try:
        hours, minutes = (int(part) for part in hhmm.split(":"))
        if not (0 <= hours <= 23 and 0 <= minutes <= 59):
            raise ValueError
    except ValueError as exc:
        raise ValueError("PUBLISH_TIME must use 24-hour HH:MM format") from exc
    zone = ZoneInfo(timezone_name)
    current = now.astimezone(zone) if now else datetime.now(zone)
    candidate = current.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    # Avoid accidentally creating an immediate public release if a run finishes just before its target.
    if candidate <= current + timedelta(minutes=20):
        candidate += timedelta(days=1)
    return candidate.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds").replace("+00:00", "Z")


def authorize_desktop(settings: Settings) -> None:
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise RuntimeError("Install YouTube dependencies with `python -m pip install -e '.[youtube]'`") from exc
    if not settings.google_client_secrets_file.is_file():
        raise RuntimeError(f"Google Desktop OAuth client file is missing: {settings.google_client_secrets_file}; see docs/YOUTUBE_OAUTH.md")
    settings.google_token_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    flow = InstalledAppFlow.from_client_secrets_file(str(settings.google_client_secrets_file), [YOUTUBE_SCOPE])
    credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    settings.google_token_file.write_text(credentials.to_json(), encoding="utf-8")
    settings.google_token_file.chmod(0o600)
    print(f"OAuth token saved locally to {settings.google_token_file}. Token contents were not displayed.")


def load_credentials(settings: Settings):
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
    except ImportError as exc:
        raise RuntimeError("Install YouTube dependencies with `python -m pip install -e '.[youtube]'`") from exc
    if not settings.google_token_file.is_file():
        raise RuntimeError(f"YouTube OAuth is not authorized. Run `mysterymind authorize` and save the token at {settings.google_token_file}.")
    credentials = Credentials.from_authorized_user_file(str(settings.google_token_file), [YOUTUBE_SCOPE])
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
        settings.google_token_file.write_text(credentials.to_json(), encoding="utf-8")
        settings.google_token_file.chmod(0o600)
    if not credentials.valid:
        raise RuntimeError("Stored YouTube authorization is invalid or expired; run `mysterymind authorize` again")
    return credentials


def verify_authorized_channel(settings: Settings, credentials) -> str:
    """Return the channel for the token and refuse an unexpected channel."""
    if not settings.youtube_channel_id:
        raise RuntimeError(
            "YOUTUBE_CHANNEL_ID is not configured; refusing to upload until the intended channel is explicitly pinned"
        )
    try:
        from google.auth.transport.requests import AuthorizedSession
    except ImportError as exc:
        raise RuntimeError("Install YouTube dependencies with `python -m pip install -e '.[youtube]'`") from exc
    with AuthorizedSession(credentials) as session:
        response = session.get(
            "https://www.googleapis.com/youtube/v3/channels",
            params={"part": "id,snippet", "mine": "true"},
            timeout=30,
        )
    if response.status_code != 200:
        raise RuntimeError(
            "Could not verify the authorized YouTube channel; re-authorize with the youtube scope "
            f"(HTTP {response.status_code})"
        )
    items = response.json().get("items", [])
    channel_id = str(items[0].get("id", "")) if items else ""
    if channel_id != settings.youtube_channel_id:
        title = str(items[0].get("snippet", {}).get("title", "unknown")) if items else "unknown"
        raise RuntimeError(
            f"Authorized channel mismatch: token resolves to {title} ({channel_id or 'unknown'}), "
            f"but this profile requires {settings.youtube_channel_id}"
        )
    return channel_id


def authorized_channel_info(settings: Settings) -> dict[str, str]:
    """Read the channel identity for the configured profile without uploading."""
    credentials = load_credentials(settings)
    try:
        from google.auth.transport.requests import AuthorizedSession
    except ImportError as exc:
        raise RuntimeError("Install YouTube dependencies with `python -m pip install -e '.[youtube]'`") from exc
    with AuthorizedSession(credentials) as session:
        response = session.get(
            "https://www.googleapis.com/youtube/v3/channels",
            params={"part": "id,snippet", "mine": "true"},
            timeout=30,
        )
    if response.status_code != 200:
        raise RuntimeError(f"Could not read the authorized YouTube channel (HTTP {response.status_code})")
    item = (response.json().get("items") or [{}])[0]
    return {"channel_id": str(item.get("id", "")), "title": str(item.get("snippet", {}).get("title", ""))}


class ResumableYouTubeUploader:
    """YouTube Data API v3 resumable upload with the session URL and byte offset persisted after each chunk."""

    def __init__(self, settings: Settings, db: Database, *, daily_limit: int = 100, sleep: Callable[[float], None] = time.sleep):
        self.settings = settings
        self.db = db
        self.daily_limit = daily_limit
        self.sleep = sleep

    def upload(self, job_id: str, video: Path, thumbnail: Path, episode: Episode, *, schedule: bool, privacy_status: str = "private", set_thumbnail: bool = True) -> str:
        job = self.db.get_job(job_id)
        if not job:
            raise ValueError(f"Unknown job id {job_id}")
        if schedule and not publish_configuration(self.settings, self.db)["effective_enabled"]:
            raise RuntimeError("Scheduled publishing is disabled. Enable the three explicit gates and confirm the channel/settings first.")
        if privacy_status not in {"private", "unlisted", "public"}:
            raise ValueError("privacy_status must be private, unlisted, or public")
        if schedule and privacy_status != "private":
            raise ValueError("Scheduled uploads must start private")
        if not video.is_file() or (set_thumbnail and not thumbnail.is_file()):
            raise RuntimeError("Quality-passed video and any required thumbnail must exist before upload")
        lock_dir = self.settings.data_dir / "upload-locks"
        lock_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (lock_dir / f"{job_id}.lock").open("a+") as lock_file:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("This job already has an upload operation in progress") from exc
            credentials = load_credentials(self.settings)
            verify_authorized_channel(self.settings, credentials)
            try:
                from google.auth.transport.requests import AuthorizedSession
            except ImportError as exc:
                raise RuntimeError("Install the YouTube requests transport using the youtube extra") from exc
            session = AuthorizedSession(credentials)
            try:
                return self._upload_authorized(session, job_id, video, thumbnail, episode, schedule=schedule, privacy_status=privacy_status, set_thumbnail=set_thumbnail)
            finally:
                session.close()
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _upload_authorized(self, session, job_id: str, video: Path, thumbnail: Path, episode: Episode, *, schedule: bool, privacy_status: str, set_thumbnail: bool) -> str:
        job = self.db.get_job(job_id) or {}
        video_id = job.get("video_id")
        previous_privacy = job.get("upload_privacy_status", "private")
        if (video_id or job.get("upload_session_url")) and previous_privacy != privacy_status:
            raise RuntimeError(f"This upload was started as {previous_privacy}; retry with the same privacy setting to avoid changing its visibility")
        if not video_id:
            session_url = job.get("upload_session_url")
            if not session_url:
                self.db.reserve_upload_call(pacific_date(), self.daily_limit)
                session_url = self._start_session(session, job_id, video, episode, schedule, privacy_status)
                self.db.update_job(job_id, upload_session_url=session_url, upload_privacy_status=privacy_status, upload_state="session_started", upload_bytes=0)
            self._validate_session_url(session_url)
            video_id = self._transfer(session, job_id, session_url, video)
            if not video_id:
                raise RuntimeError("YouTube completed the media transfer without returning a video ID")
            self.db.update_job(job_id, video_id=video_id, upload_state="video_uploaded", upload_session_url=None)
        if set_thumbnail:
            try:
                self._set_thumbnail(session, video_id, thumbnail)
            except RuntimeError as exc:
                if "HTTP 403" in str(exc):
                    # The media upload and its private/publishAt status have already
                    # succeeded. A channel without custom-thumbnail permission can
                    # still publish with YouTube's automatically selected frame.
                    logger.warning(
                        "YouTube rejected the custom thumbnail; continuing with the uploaded video",
                        extra={"job_id": job_id, "stage": "upload", "event": "thumbnail_permission_unavailable"},
                    )
                else:
                    self.db.update_job(job_id, upload_state="thumbnail_failed")
                    raise
            except Exception:
                self.db.update_job(job_id, upload_state="thumbnail_failed")
                raise
        outcome = "scheduled" if schedule else {"private": "private_uploaded", "unlisted": "unlisted_uploaded", "public": "public_uploaded"}[privacy_status]
        if job.get("upload_state") not in {"scheduled", "private_uploaded", "unlisted_uploaded", "public_uploaded"}:
            self.db.update_job(job_id, upload_state=outcome)
        return video_id

    def _start_session(self, session, job_id: str, video: Path, episode: Episode, schedule: bool, privacy_status: str) -> str:
        status: dict[str, str | bool] = {"privacyStatus": privacy_status}
        if schedule:
            job = self.db.get_job(job_id) or {}
            try:
                job_result = json.loads(job.get("result_json") or "{}")
            except json.JSONDecodeError:
                job_result = {}
            asset_kind = "short" if job_result.get("asset_kind") == "short" else "video"
            status["publishAt"] = next_publish_time(self.settings, self.db, asset_kind=asset_kind)
        body = {
            "snippet": {"title": episode.title, "description": episode.description[:5000], "tags": episode.tags, "categoryId": episode.category_id},
            "status": status,
        }
        url = UPLOAD_START + "?" + urlencode({"uploadType": "resumable", "part": "snippet,status"})
        headers = {
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(video.stat().st_size),
            "X-Upload-Content-Type": "video/mp4",
        }
        response = session.post(url, data=json.dumps(body).encode("utf-8"), headers=headers, timeout=60)
        if response.status_code not in {200, 201}:
            raise RuntimeError(f"YouTube rejected resumable upload setup (HTTP {response.status_code}); see logs for request ID")
        location = response.headers.get("Location")
        if not location:
            raise RuntimeError("YouTube did not return a resumable session URL")
        self._validate_session_url(location)
        return location

    @staticmethod
    def _validate_session_url(url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in {"www.googleapis.com", "youtube.googleapis.com"}:
            raise RuntimeError("Stored resumable session URL is not an approved YouTube API host")

    def _probe(self, session, session_url: str, size: int) -> tuple[int, str | None]:
        response = session.put(session_url, data=b"", headers={"Content-Length": "0", "Content-Range": f"bytes */{size}", "Content-Type": "video/mp4"}, timeout=60)
        if response.status_code in {200, 201}:
            return size, (response.json() or {}).get("id")
        if response.status_code == 308:
            match = re.fullmatch(r"bytes=0-(\d+)", response.headers.get("Range", ""))
            return (int(match.group(1)) + 1 if match else 0), None
        if response.status_code in {404, 410}:
            raise RuntimeError("YouTube resumable session expired or disappeared; upload state is uncertain, so no replacement upload was started")
        if response.status_code >= 500 or response.status_code == 429:
            raise ConnectionError(f"Temporary YouTube session probe response {response.status_code}")
        raise RuntimeError(f"YouTube resumable session probe failed (HTTP {response.status_code})")

    def _transfer(self, session, job_id: str, session_url: str, video: Path) -> str | None:
        size = video.stat().st_size
        try:
            offset, video_id = self._probe(session, session_url, size)
        except ConnectionError:
            self.sleep(2)
            offset, video_id = self._probe(session, session_url, size)
        if video_id:
            return video_id
        retry_index = 0
        with video.open("rb") as handle:
            while offset < size:
                handle.seek(offset)
                chunk = handle.read(min(CHUNK_SIZE, size - offset))
                if not chunk:
                    raise RuntimeError("Video file ended before the resumable upload completed")
                end = offset + len(chunk) - 1
                try:
                    response = session.put(
                        session_url, data=chunk,
                        headers={"Content-Length": str(len(chunk)), "Content-Type": "video/mp4", "Content-Range": f"bytes {offset}-{end}/{size}"},
                        timeout=180,
                    )
                except Exception as exc:
                    if exc.__class__.__module__.startswith("requests") and retry_index < 5:
                        self.sleep(2**retry_index)
                        retry_index += 1
                        offset, video_id = self._probe(session, session_url, size)
                        if video_id:
                            return video_id
                        self.db.update_job(job_id, upload_bytes=offset, upload_state="uploading")
                        continue
                    raise
                if response.status_code in {200, 201}:
                    return (response.json() or {}).get("id")
                if response.status_code == 308:
                    retry_index = 0
                    match = re.fullmatch(r"bytes=0-(\d+)", response.headers.get("Range", ""))
                    offset = int(match.group(1)) + 1 if match else 0
                    self.db.update_job(job_id, upload_bytes=offset, upload_state="uploading")
                    continue
                if response.status_code >= 500 or response.status_code == 429:
                    if retry_index >= 5:
                        raise RuntimeError(f"YouTube stayed unavailable after {retry_index} retries")
                    self.sleep(2**retry_index)
                    retry_index += 1
                    offset, video_id = self._probe(session, session_url, size)
                    if video_id:
                        return video_id
                    self.db.update_job(job_id, upload_bytes=offset, upload_state="uploading")
                    continue
                raise RuntimeError(f"YouTube resumable video transfer failed (HTTP {response.status_code})")
        # A full byte range should normally have returned the final resource. Probe once before treating it as uncertain.
        offset, video_id = self._probe(session, session_url, size)
        if video_id:
            return video_id
        self.db.update_job(job_id, upload_bytes=offset, upload_state="uploading")
        return None

    @staticmethod
    def _set_thumbnail(session, video_id: str, thumbnail: Path) -> None:
        mime = mimetypes.guess_type(thumbnail.name)[0] or "image/jpeg"
        url = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set?" + urlencode({"uploadType": "media", "videoId": video_id})
        with thumbnail.open("rb") as handle:
            response = session.post(url, data=handle, headers={"Content-Type": mime}, timeout=90)
        if response.status_code not in {200, 201}:
            raise RuntimeError(f"YouTube thumbnail upload failed (HTTP {response.status_code}); the uploaded video remains private/scheduled")


def create_upload_client(settings: Settings, db: Database) -> ResumableYouTubeUploader:
    limit = int(os.getenv("YOUTUBE_DAILY_UPLOAD_LIMIT", "100"))
    if limit < 1:
        raise ValueError("YOUTUBE_DAILY_UPLOAD_LIMIT must be positive")
    return ResumableYouTubeUploader(settings, db, daily_limit=limit)
