from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .config import Settings
from .models import Scene
from .utils import safe_json_write

logger = logging.getLogger("mysterymind.pixabay")

_STOP_WORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "by", "from",
    "how", "why", "what", "when", "his", "her", "its", "their", "about", "over", "under",
    "warren", "buffett", "berkshire", "hathaway", "national", "indemnity", "s", "p", "500",
    "letter", "2026", "2025", "long", "term", "mindset", "legacy", "future", "philosophy",
    "chapter", "story", "video", "footage", "animation", "animated", "cinematic", "shot",
    "power", "simple", "idea", "role", "better", "measure", "record", "outperformance",
}
_RELATED_TAGS = {
    "invest": {"investing", "investment", "finance", "stock", "stocks"},
    "investing": {"invest", "investment", "finance", "stock", "stocks"},
    "investment": {"invest", "investing", "finance", "stock", "stocks"},
    "investments": {"invest", "investing", "finance", "stock", "stocks"},
    "stock": {"stocks", "stockmarket", "market", "finance"},
    "stocks": {"stock", "stockmarket", "market", "finance"},
    "compounding": {"compound", "growth", "finance", "investment"},
    "compound": {"compounding", "growth", "finance", "investment"},
    "performance": {"growth", "graph", "chart", "finance"},
    "earnings": {"profit", "profits", "accounting", "business", "finance"},
    "owner": {"ownership", "business", "company"},
    "partners": {"partner", "people", "team", "business"},
    "insurance": {"insurer", "claim", "claims", "risk", "finance"},
    "float": {"insurance", "finance"},
    "patience": {"patience", "meditation", "calm", "time"},
    "quality": {"quality", "business", "company"},
    "leadership": {"leadership", "leader", "business", "team"},
    "executives": {"executive", "leader", "leadership", "business"},
    "executive": {"executives", "leader", "leadership", "business"},
    "alpha": {"value", "investment", "finance", "stock"},
    "sharpe": {"investment", "finance", "stock", "risk"},
    "ownership": {"owner", "business", "company"},
    "durable": {"business", "company", "quality"},
    "advantage": {"business", "company", "quality"},
}


def _tokens(value: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", value.lower()) if len(token) > 2 and token not in _STOP_WORDS}


def _relevance(query: str, tags: str) -> tuple[int, int]:
    query_tokens = _tokens(query)
    tag_tokens = _tokens(tags.replace(",", " "))
    exact_matches = query_tokens & tag_tokens
    related_matches: set[str] = set()
    for token in query_tokens:
        related_matches.update(_RELATED_TAGS.get(token, ()))
    related_matches &= tag_tokens
    return len(exact_matches), len(related_matches)


class PixabayClient:
    """Fetch licensed, moving Pixabay clips and cache API search responses for 24 hours."""

    API = "https://pixabay.com/api/videos/"
    LICENSE = "https://pixabay.com/service/license-summary/"
    CACHE_SECONDS = 24 * 60 * 60
    MAX_BYTES = 100 * 1024 * 1024

    def __init__(self, settings: Settings):
        self.settings = settings

    def fetch(self, scenes: list[Scene], job_dir: Path) -> list[dict]:
        if not self.settings.pixabay_api_key:
            raise RuntimeError("Set PIXABAY_API_KEY in .env before using Pixabay animated clips")

        asset_dir = job_dir / "assets"
        asset_dir.mkdir(parents=True, exist_ok=True)
        used_ids: set[int] = set()
        manifest: list[dict] = []
        for index, scene in enumerate(scenes, start=1):
            try:
                clip = self._find_clip(scene, used_ids)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                logger.warning("Pixabay search failed; original scene illustration will be used",
                               extra={"scene_index": index, "error_type": type(exc).__name__})
                clip = None
            if not clip:
                logger.info("No suitable Pixabay moving clip found; original scene illustration will be used",
                            extra={"scene_index": index})
                continue
            video_id, video, file_url = clip
            path = asset_dir / f"pixabay_scene_{index:02d}.mp4"
            try:
                self._download(file_url, path)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                logger.warning("Pixabay clip download failed; original scene illustration will be used",
                               extra={"scene_index": index, "error_type": type(exc).__name__})
                continue

            used_ids.add(video_id)
            record = {
                "scene": index,
                "local_path": str(path),
                "provider": "Pixabay",
                "media_type": "video",
                "video_id": video_id,
                "contributor": video.get("user", "Pixabay contributor"),
                "source_url": video.get("pageURL", "https://pixabay.com/videos/"),
                "license_url": self.LICENSE,
                "alt_description": video.get("tags", ""),
            }
            scene.asset_path = str(path)
            scene.attribution = record
            manifest.append(record)

        safe_json_write(job_dir / "assets.json", {
            "provider": "Pixabay moving video clips with original illustration fallback",
            "license_url": self.LICENSE,
            "assets": manifest,
        })
        return manifest

    def _find_clip(self, scene: Scene, used_ids: set[int]) -> tuple[int, dict, str] | None:
        # LLM headings often contain generic words such as “power” and “role”.
        # Use the scene's explicit visual search terms so they cannot dominate
        # a precise subject query with unrelated stock footage.
        queries = [scene.search_terms.strip()] if scene.search_terms.strip() else []
        candidates: list[tuple[tuple[int, int, int, int], int, dict, str]] = []
        for query in filter(None, queries):
            for video_type in ("animation", "all"):
                payload = self._search(query[:100], video_type)
                videos = payload.get("hits", [])
                for video in videos:
                    try:
                        video_id = int(video["id"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    if video_id in used_ids:
                        continue
                    exact, related = _relevance(query, str(video.get("tags", "")))
                    # Search relevance alone is not enough: stock APIs often
                    # return visually attractive but unrelated clips. For a
                    # multi-concept scene, require at least two exact topic
                    # tags; a single broad match such as "insurance" on a
                    # Halloween piggy-bank clip is not sufficient. Use the
                    # still photo or original scene artwork for every gap.
                    if (len(_tokens(query)) >= 2 and exact < 2) or (len(_tokens(query)) == 1 and exact < 1):
                        continue
                    files = video.get("videos") or {}
                    choices = [files.get("medium"), files.get("large"), files.get("small")]
                    for item in choices:
                        if not isinstance(item, dict) or int(item.get("width") or 0) < 1280:
                            continue
                        url = item.get("url", "")
                        parsed = urllib.parse.urlsplit(url)
                        if parsed.scheme == "https" and parsed.hostname == "cdn.pixabay.com" and parsed.path.lower().endswith(".mp4"):
                            rank = (exact, related, min(int(item.get("width") or 0), 3840), int(video.get("duration") or 0))
                            candidates.append((rank, video_id, video, url))
                            break
        if not candidates:
            return None
        _, video_id, video, url = max(candidates, key=lambda item: item[0])
        return video_id, video, url

    def _search(self, query: str, video_type: str) -> dict:
        cache_key = hashlib.sha256(f"{query.lower()}\0{video_type}".encode("utf-8")).hexdigest()
        cache_path = self.settings.data_dir / "pixabay-cache" / f"{cache_key}.json"
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if time.time() - float(cached.get("fetched_at", 0)) < self.CACHE_SECONDS:
                payload = cached.get("payload")
                if isinstance(payload, dict):
                    return payload
        except (OSError, ValueError, json.JSONDecodeError, TypeError):
            pass

        params = urllib.parse.urlencode({
            "key": self.settings.pixabay_api_key,
            "q": query,
            "video_type": video_type,
            "per_page": 12,
            "safesearch": "true",
            "min_width": 1280,
        })
        request = urllib.request.Request(
            self.API + "?" + params,
            headers={"Accept": "application/json", "User-Agent": "MysteryMindAI/0.1"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read(5_000_000).decode("utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("hits", []), list):
            raise ValueError("Pixabay returned an unexpected video search response")
        safe_json_write(cache_path, {"fetched_at": time.time(), "payload": payload})
        return payload

    def _download(self, url: str, output: Path) -> None:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname != "cdn.pixabay.com":
            raise ValueError("Pixabay returned an invalid media URL")
        request = urllib.request.Request(url, headers={"User-Agent": "MysteryMindAI/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response:
            content_type = response.headers.get("Content-Type", "")
            data = response.read(self.MAX_BYTES + 1)
        if len(data) > self.MAX_BYTES or len(data) < 10_000:
            raise ValueError("Pixabay video was too large or unexpectedly small")
        if content_type and not content_type.startswith("video/"):
            raise ValueError("Pixabay returned a non-video asset")
        output.write_bytes(data)
        output.chmod(0o600)
