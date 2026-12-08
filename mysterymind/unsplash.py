from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from .config import Settings
from .models import Scene
from .utils import safe_json_write

logger = logging.getLogger("mysterymind.unsplash")


class UnsplashClient:
    """Human-selected Unsplash photos for a local visual refresh."""

    API = "https://api.unsplash.com"
    MAX_BYTES = 30 * 1024 * 1024

    def __init__(self, settings: Settings):
        self.settings = settings

    def fetch_for_scenes(self, scenes: list[Scene], job_dir: Path) -> list[dict]:
        """Automatically select one relevant Unsplash still per scene for scheduled runs."""
        if not self.settings.unsplash_access_key:
            raise RuntimeError("Set UNSPLASH_ACCESS_KEY in .env before using Unsplash assets")

        asset_dir = job_dir / "assets"
        asset_dir.mkdir(parents=True, exist_ok=True)
        manifest: list[dict] = []
        used_ids: set[str] = set()
        for index, scene in enumerate(scenes, start=1):
            # In automatic mode, moving footage from Pixabay takes priority.
            # Fill only the gaps with Unsplash stills so provider fallback is
            # scene-specific and never replaces a usable video clip.
            if scene.asset_path and Path(scene.asset_path).is_file():
                continue
            query = (scene.search_terms.strip() or scene.heading)[:180]
            try:
                payload = self._api_json(self.API + "/search/photos?" + urllib.parse.urlencode({
                    "query": query,
                    "orientation": "landscape",
                    "per_page": 5,
                    "content_filter": "high",
                }))
                photos = [photo for photo in payload.get("results", []) if photo.get("id") not in used_ids]
                photo = next((item for item in photos if item.get("urls", {}).get("regular")
                              and item.get("links", {}).get("download_location")), None)
                if not photo:
                    continue

                path = asset_dir / f"unsplash_scene_{index:02d}.jpg"
                self._track_download(photo["links"]["download_location"])
                self._download(photo["urls"]["regular"], path)
                user = photo.get("user", {})
                attribution = {
                    "provider": "Unsplash",
                    "photo_id": photo["id"],
                    "photographer": user.get("name", "Unknown photographer"),
                    "photographer_url": self._with_attribution_params(user.get("links", {}).get("html", "https://unsplash.com")),
                    "source_url": self._with_attribution_params(photo.get("links", {}).get("html", "https://unsplash.com")),
                    "asset_url": photo["urls"]["regular"],
                    "license_url": "https://unsplash.com/license",
                    "alt_description": photo.get("alt_description") or photo.get("description") or "",
                }
                scene.asset_path = str(path)
                scene.attribution = attribution
                used_ids.add(photo["id"])
                manifest.append({"scene": index, "local_path": str(path), **attribution})
            except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
                logger.warning("Unsplash image unavailable for scene; original illustration will be used",
                               extra={"scene_index": index, "error_type": type(exc).__name__})

        safe_json_write(job_dir / "assets.json", {
            "provider": "Unsplash automatically selected photos with original illustration fallback",
            "assets": manifest,
        })
        return manifest

    def select_for_scenes(
        self,
        scenes: list[Scene],
        job_dir: Path,
        *,
        input_fn: Callable[[str], str] = input,
        print_fn: Callable[..., None] = print,
    ) -> list[dict]:
        if not self.settings.unsplash_access_key:
            raise RuntimeError("Set UNSPLASH_ACCESS_KEY in .env before choosing Unsplash photos")

        asset_dir = job_dir / "assets"
        asset_dir.mkdir(parents=True, exist_ok=True)
        manifest: list[dict] = []
        used_ids: set[str] = set()
        for index, scene in enumerate(scenes, start=1):
            query = scene.search_terms.strip() or scene.heading
            payload = self._api_json(self.API + "/search/photos?" + urllib.parse.urlencode({
                "query": query,
                "orientation": "landscape",
                "per_page": 5,
                "content_filter": "high",
            }))
            photos = [photo for photo in payload.get("results", []) if photo.get("id") not in used_ids]
            print_fn(f"\nScene {index}/{len(scenes)}: {scene.heading}")
            print_fn(f"Search: {query}")
            if not photos:
                print_fn("No unused Unsplash photos found; keeping the original scene graphic.")
                continue
            for choice, photo in enumerate(photos, start=1):
                description = photo.get("alt_description") or photo.get("description") or "No description"
                photographer = photo.get("user", {}).get("name", "Unknown photographer")
                print_fn(f"  {choice}. {description[:150]} — {photographer}")
                print_fn(f"     {photo.get('links', {}).get('html', '')}")
            while True:
                selected = input_fn("Choose 1-5, or 0 to keep the original graphic: ").strip()
                if selected == "0":
                    break
                if selected.isdigit() and 1 <= int(selected) <= len(photos):
                    photo = photos[int(selected) - 1]
                    break
                print_fn("Enter one of the listed numbers, or 0 to skip.")
            if selected == "0":
                continue

            path = asset_dir / f"unsplash_scene_{index:02d}.jpg"
            try:
                self._track_download(photo["links"]["download_location"])
                self._download(photo["urls"]["regular"], path)
            except (KeyError, OSError, ValueError, json.JSONDecodeError) as exc:
                print_fn(f"Could not save the selected photo ({exc}); keeping the original scene graphic.")
                continue

            used_ids.add(photo["id"])
            photographer_url = self._with_attribution_params(photo.get("user", {}).get("links", {}).get("html", "https://unsplash.com"))
            source_url = self._with_attribution_params(photo.get("links", {}).get("html", "https://unsplash.com"))
            scene.asset_path = str(path)
            scene.attribution = {
                "provider": "Unsplash",
                "photo_id": photo["id"],
                "photographer": photo.get("user", {}).get("name", "Unknown photographer"),
                "photographer_url": photographer_url,
                "source_url": source_url,
                "asset_url": photo["urls"]["regular"],
                "license_url": "https://unsplash.com/license",
            }
            manifest.append({"scene": index, "local_path": str(path), **scene.attribution})

        safe_json_write(job_dir / "assets.json", {
            "provider": "Unsplash human-selected photos with original graphic fallback",
            "assets": manifest,
        })
        return manifest

    def _api_json(self, url: str) -> dict:
        request = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Client-ID {self.settings.unsplash_access_key}",
                "Accept-Version": "v1",
                "Accept": "application/json",
                "User-Agent": "MysteryMindAI/0.1",
            },
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            value = json.loads(response.read(2_000_000).decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Unsplash returned an unexpected response")
        return value

    def _track_download(self, url: str) -> None:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.hostname != "api.unsplash.com":
            raise ValueError("Unsplash returned an invalid download-tracking URL")
        self._api_json(url)

    def _download(self, url: str, output: Path) -> None:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.hostname != "images.unsplash.com":
            raise ValueError("Unsplash returned an invalid image URL")
        request = urllib.request.Request(url, headers={"User-Agent": "MysteryMindAI/0.1"})
        with urllib.request.urlopen(request, timeout=45) as response:
            content_type = response.headers.get("Content-Type", "")
            data = response.read(self.MAX_BYTES + 1)
        if len(data) > self.MAX_BYTES or (content_type and not content_type.startswith("image/")):
            raise ValueError("Unsplash image was unexpectedly large or was not an image")
        if len(data) < 10_000:
            raise ValueError("Unsplash image response was unexpectedly small")
        output.write_bytes(data)
        output.chmod(0o600)

    @staticmethod
    def _with_attribution_params(url: str) -> str:
        parts = urllib.parse.urlsplit(url)
        query = [(key, value) for key, value in urllib.parse.parse_qsl(parts.query) if key not in {"utm_source", "utm_medium"}]
        query.extend([("utm_source", "mysterymind"), ("utm_medium", "referral")])
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), parts.fragment))
