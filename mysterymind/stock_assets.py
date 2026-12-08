from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

from .config import Settings
from .models import Scene
from .utils import safe_json_write


class PexelsClient:
    API = "https://api.pexels.com/videos/search"
    MAX_BYTES = 100 * 1024 * 1024

    def __init__(self, settings: Settings):
        self.settings = settings

    def fetch(self, scenes: list[Scene], job_dir: Path) -> list[dict]:
        manifest: list[dict] = []
        if self.settings.stock_provider not in {"pexels", "auto"} or not self.settings.pexels_api_key:
            # In auto mode Pixabay remains the first choice; this client is a
            # gap filler and must leave already selected scenes untouched.
            if self.settings.stock_provider != "auto":
                safe_json_write(job_dir / "assets.json", {"provider": "original_graphics", "assets": []})
            return manifest
        asset_dir = job_dir / "assets"
        asset_dir.mkdir(parents=True, exist_ok=True)
        for index, scene in enumerate(scenes, start=1):
            if scene.asset_path and Path(scene.asset_path).is_file():
                continue
            try:
                record = self._fetch_one(scene.search_terms or scene.heading, asset_dir / f"scene_{index:02d}.mp4")
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                record = None
            if record:
                scene.asset_path = record["local_path"]
                scene.attribution = {"provider": "Pexels", "photographer": record["photographer"], "source_url": record["source_url"], "asset_url": record["asset_url"], "license_url": "https://www.pexels.com/license/"}
                manifest.append({key: value for key, value in record.items() if key != "local_path"} | {"local_path": scene.asset_path, "scene": index})
        safe_json_write(job_dir / "assets.json", {"provider": "Pexels with original graphic fallback", "license_url": "https://www.pexels.com/license/", "assets": manifest})
        return manifest

    def _fetch_one(self, query: str, output: Path) -> dict | None:
        params = urllib.parse.urlencode({"query": query, "per_page": 5, "orientation": "landscape", "size": "large"})
        request = urllib.request.Request(self.API + "?" + params, headers={"Authorization": self.settings.pexels_api_key, "Accept": "application/json", "User-Agent": "MysteryMindAI/0.1"})
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.loads(response.read(2_000_000).decode("utf-8"))
        for video in data.get("videos", []):
            files = [entry for entry in video.get("video_files", []) if int(entry.get("width") or 0) >= 1280]
            files.sort(key=lambda item: (int(item.get("width") or 0), int(item.get("height") or 0)), reverse=True)
            if not files:
                continue
            asset_url = files[0].get("link", "")
            host = urllib.parse.urlparse(asset_url).hostname or ""
            if not asset_url.startswith("https://") or not (host == "pexels.com" or host.endswith(".pexels.com")):
                continue
            req = urllib.request.Request(asset_url, headers={"User-Agent": "MysteryMindAI/0.1"})
            with urllib.request.urlopen(req, timeout=60) as response:
                content_type = response.headers.get("Content-Type", "")
                payload = response.read(self.MAX_BYTES + 1)
            if len(payload) > self.MAX_BYTES or (content_type and not content_type.startswith("video/")):
                continue
            if len(payload) < 10_000:
                continue
            output.write_bytes(payload)
            output.chmod(0o600)
            return {
                "local_path": str(output),
                "source_url": video.get("url", ""),
                "asset_url": asset_url,
                "photographer": video.get("user", {}).get("name", "Pexels contributor"),
                "photographer_url": video.get("user", {}).get("url", ""),
                "duration_seconds": video.get("duration"),
                "license_url": "https://www.pexels.com/license/",
            }
        return None
