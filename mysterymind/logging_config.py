from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

_SECRET_RE = re.compile(r"(?i)(access_token|refresh_token|client_secret|api[_-]?key|authorization|bearer|token)(\s*[=:]\s*)([^\s,;]+)")
_CONTEXT_FIELDS = (
    "job_id", "stage", "event", "attempt", "duration_seconds", "elapsed_seconds",
    "model", "purpose", "adapter", "error_type", "max_tokens", "response_chars", "output_tokens", "prompt_tokens",
    "chunk_count", "scene", "scene_count", "word_count", "source_count", "asset_count", "frame",
    "bytes", "passed", "failed_checks", "cache_hit", "mode", "status", "progress_percent", "progress_seconds",
)


def redact(value: str) -> str:
    return _SECRET_RE.sub(r"\1\2[REDACTED]", value)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        for key in _CONTEXT_FIELDS:
            if hasattr(record, key):
                payload[key] = _safe_log_value(getattr(record, key))
        if record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def _safe_log_value(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_safe_log_value(item) for item in value[:30]]
    if isinstance(value, dict):
        return {str(key)[:80]: _safe_log_value(item) for key, item in list(value.items())[:30]}
    return redact(str(value))


def configure_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    formatter = JsonFormatter()
    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    root.addHandler(stream)
    try:
        file_handler = logging.FileHandler(log_dir / "mysterymind.log", encoding="utf-8")
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
        (log_dir / "mysterymind.log").chmod(0o600)
    except OSError:
        pass
