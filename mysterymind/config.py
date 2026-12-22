from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> None:
    """Load simple KEY=value dotenv entries without overriding shell environment."""
    if not path.is_file():
        return
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, raw = stripped.split("=", 1)
            key = key.strip()
            if not key or key in os.environ:
                continue
            value = raw.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                try:
                    value = shlex.split(value)[0]
                except (ValueError, IndexError):
                    value = value[1:-1]
            os.environ[key] = value
    except OSError:
        return


def _path_env(name: str, default: str, base: Path = ROOT) -> Path:
    value = Path(os.getenv(name, default)).expanduser()
    return value if value.is_absolute() else (base / value).resolve()


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    root: Path
    host: str
    port: int
    data_dir: Path
    output_dir: Path
    log_dir: Path
    db_path: Path
    timezone: str
    publish_time: str
    short_publish_time: str
    min_free_disk_gb: float
    ollama_url: str
    ollama_model: str
    piper_bin: str
    piper_model_path: Path
    piper_model_card_path: Path
    piper_voice_license_approved: bool
    piper_length_scale: float
    video_render_style: str
    stock_provider: str
    pexels_api_key: str
    pixabay_api_key: str
    unsplash_access_key: str
    serpapi_key: str
    hf_token: str
    pollinations_api_key: str
    google_client_secrets_file: Path
    google_token_file: Path
    youtube_channel_id: str
    youtube_upload_enabled: bool
    auto_schedule_publish: bool
    channel_confirmed: bool
    scheduler_trigger_token: str
    dashboard_token: str
    alert_webhook_url: str
    smithsonian_api_key: str
    research_email: str
    research_rss_feeds: tuple[str, ...]
    trend_regions: tuple[str, ...]
    topics_file: Path

    @classmethod
    def load(cls, root: Path = ROOT) -> "Settings":
        _load_env_file(root / ".env")
        data_dir = _path_env("DATA_DIR", "data", root)
        output_dir = _path_env("OUTPUT_DIR", "output", root)
        log_dir = _path_env("LOG_DIR", "logs", root)
        db_default = str(data_dir / "mysterymind.sqlite3")
        rss = tuple(v.strip() for v in os.getenv("RESEARCH_RSS_FEEDS", "").split(",") if v.strip())
        trend_regions = tuple(dict.fromkeys(v.strip().upper() for v in os.getenv("TREND_REGIONS", "IN,US,GB,CA,AU,DE,FR,BR,JP").split(",") if v.strip()))
        video_render_style = os.getenv("VIDEO_RENDER_STYLE", "legacy").strip().lower()
        if video_render_style not in {"legacy", "stickman", "stickman_with_shorts", "editorial", "editorial_with_shorts", "image_storyboard", "coded_editorial", "animated_2d", "dynamic_documentary", "cartoon_documentary"}:
            raise ValueError("VIDEO_RENDER_STYLE must be legacy, stickman, stickman_with_shorts, editorial, editorial_with_shorts, image_storyboard, coded_editorial, animated_2d, dynamic_documentary, or cartoon_documentary")
        return cls(
            root=root,
            host=os.getenv("APP_HOST", "127.0.0.1"),
            port=int(os.getenv("APP_PORT", "8000")),
            data_dir=data_dir,
            output_dir=output_dir,
            log_dir=log_dir,
            db_path=_path_env("DATABASE_PATH", db_default, root),
            timezone=os.getenv("TIMEZONE", "Asia/Kolkata"),
            publish_time=os.getenv("PUBLISH_TIME", "08:00"),
            short_publish_time=os.getenv("SHORT_PUBLISH_TIME", "18:00"),
            min_free_disk_gb=float(os.getenv("MIN_FREE_DISK_GB", "3")),
            ollama_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
            ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2:3b"),
            piper_bin=os.getenv("PIPER_BIN", "piper"),
            piper_model_path=_path_env("PIPER_MODEL_PATH", "voices/en_US-john-medium.onnx", root),
            piper_model_card_path=_path_env("PIPER_MODEL_CARD_PATH", "voices/MODEL_CARD-en_US-john-medium.md", root),
            piper_voice_license_approved=_bool("PIPER_VOICE_LICENSE_APPROVED"),
            piper_length_scale=float(os.getenv("PIPER_LENGTH_SCALE", "1.0")),
            video_render_style=video_render_style,
            stock_provider=os.getenv("STOCK_PROVIDER", "auto").lower(),
            pexels_api_key=os.getenv("PEXELS_API_KEY", ""),
            pixabay_api_key=os.getenv("PIXABAY_API_KEY", ""),
            unsplash_access_key=os.getenv("UNSPLASH_ACCESS_KEY", ""),
            serpapi_key=os.getenv("SERPAPI_KEY", ""),
            hf_token=os.getenv("HF_TOKEN", ""),
            pollinations_api_key=os.getenv("POLLINATIONS_API_KEY", os.getenv("Pollination_KEY", "")),
            google_client_secrets_file=_path_env("GOOGLE_CLIENT_SECRETS_FILE", "secrets/client_secret.json", root),
            google_token_file=_path_env("GOOGLE_TOKEN_FILE", "secrets/youtube-token.json", root),
            youtube_channel_id=os.getenv("YOUTUBE_CHANNEL_ID", "").strip(),
            youtube_upload_enabled=_bool("YOUTUBE_UPLOAD_ENABLED"),
            auto_schedule_publish=_bool("AUTO_SCHEDULE_PUBLISH"),
            channel_confirmed=_bool("CHANNEL_CONFIRMED"),
            scheduler_trigger_token=os.getenv("SCHEDULER_TRIGGER_TOKEN", ""),
            dashboard_token=os.getenv("DASHBOARD_TOKEN", ""),
            alert_webhook_url=os.getenv("ALERT_WEBHOOK_URL", ""),
            smithsonian_api_key=os.getenv("SMITHSONIAN_API_KEY", ""),
            research_email=os.getenv("RESEARCH_EMAIL", ""),
            research_rss_feeds=rss,
            trend_regions=trend_regions or ("IN", "US", "GB", "CA", "AU", "DE", "FR", "BR", "JP"),
            topics_file=_path_env("TOPICS_FILE", "config/topics.json", root),
        )

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.output_dir, self.log_dir, self.db_path.parent, self.google_token_file.parent):
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                path.chmod(0o700)
            except OSError:
                pass

    @property
    def publish_enabled(self) -> bool:
        return self.youtube_upload_enabled and self.auto_schedule_publish and self.channel_confirmed

    def checklist(self) -> Iterable[tuple[str, bool]]:
        yield "YouTube upload enabled", self.youtube_upload_enabled
        yield "Automatic publishing enabled", self.auto_schedule_publish
        yield "Channel and schedule explicitly confirmed", self.channel_confirmed
