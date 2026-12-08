from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TypeVar
from urllib.error import HTTPError, URLError

T = TypeVar("T")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_key(value: str) -> str:
    # Separate punctuation before ASCII transliteration: em dashes and other
    # Unicode punctuation otherwise disappear and join neighboring words.
    spaced = "".join(" " if unicodedata.category(char).startswith("P") else char for char in value)
    plain = unicodedata.normalize("NFKD", spaced).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", plain).strip()


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w’'-]+\b", text))


def safe_json_write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def retry_call(
    operation: Callable[[], T], *, attempts: int = 4, base_seconds: float = 1.0,
    retry_statuses: tuple[int, ...] = (408, 429, 500, 502, 503, 504), sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Retry transient network errors with bounded exponential backoff."""
    last_error: Exception | None = None
    for index in range(attempts):
        try:
            return operation()
        except HTTPError as exc:
            if exc.code not in retry_statuses:
                raise
            last_error = exc
        except (URLError, TimeoutError, ConnectionError) as exc:
            last_error = exc
        if index + 1 < attempts:
            sleep(base_seconds * (2**index))
    if last_error:
        raise last_error
    raise RuntimeError("retry_call called without attempts")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_json_response(text: str) -> dict[str, Any]:
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I | re.S)
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object from the language model")
    return value
