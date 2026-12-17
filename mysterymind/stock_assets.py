from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from .config import Settings
from .models import Scene
from .utils import safe_json_write

logger = logging.getLogger("mysterymind.assets")


class SerpApiImageClient:
    """Fetch one correlated Google Image result per scene via SerpApi."""

    API = "https://www.searchapi.io/api/v1/search"
    MAX_BYTES = 20 * 1024 * 1024

    def __init__(self, settings: Settings):
        self.settings = settings

    def fetch(self, scenes: list[Scene], job_dir: Path) -> list[dict]:
        if not self.settings.serpapi_key:
            raise RuntimeError("Set SERPAPI_KEY in .env before using SerpApi images")
        asset_dir = job_dir / "assets"
        asset_dir.mkdir(parents=True, exist_ok=True)
        manifest: list[dict] = []
        used: set[str] = set()
        for index, scene in enumerate(scenes, start=1):
            query = (scene.search_terms.strip() or scene.visual_prompt or scene.heading)[:180]
            try:
                # Use the Authorization header instead of api_key in the URL.
                # Instabox Secrets safely proxy headers, while query-string
                # credentials would remain a non-working placeholder.
                params = urllib.parse.urlencode({"engine": "google_images", "q": query, "page": "1", "safe": "active", "aspect_ratio": "wide"})
                request = urllib.request.Request(
                    self.API + "?" + params,
                    headers={"User-Agent": "MysteryMindAI/0.1", "Authorization": f"Bearer {self.settings.serpapi_key}"},
                )
                with urllib.request.urlopen(request, timeout=30) as response:
                    payload = json.loads(response.read(3_000_000).decode("utf-8"))
                result = next((item for item in payload.get("images", [])
                               if isinstance(item.get("original"), dict)
                               and item.get("original", {}).get("link")
                               and item.get("original", {}).get("link") not in used), None)
                if not result:
                    continue
                image_url = result["original"]["link"]
                host = urllib.parse.urlparse(image_url).hostname or ""
                if not image_url.startswith("https://") or not host:
                    continue
                path = asset_dir / f"serpapi_scene_{index:02d}.jpg"
                req = urllib.request.Request(image_url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=45) as response:
                    data = response.read(self.MAX_BYTES + 1)
                    content_type = response.headers.get("Content-Type", "")
                if len(data) > self.MAX_BYTES or len(data) < 10_000 or (content_type and not content_type.startswith("image/")):
                    continue
                path.write_bytes(data); path.chmod(0o600)
                attribution = {"provider": "SerpApi/Google Images", "query": query,
                               "source_url": result.get("source", {}).get("link", ""), "asset_url": image_url,
                               "license_url": "https://support.google.com/websearch/answer/29508"}
                scene.asset_path = str(path)
                scene.attribution = attribution
                used.add(image_url)
                manifest.append({"scene": index, "local_path": str(path), **attribution})
            except urllib.error.HTTPError as exc:
                if exc.code in {401, 403}:
                    # A revoked/expired search credential must not take down
                    # the episode. Leave this scene unresolved so the
                    # renderer's topic-specific procedural fallback can draw
                    # it, and surface the provider failure in the log.
                    logger.warning("SerpApi image request rejected; using procedural visual fallback", extra={"stage": "assets", "event": "asset_provider_fallback", "status": exc.code})
                    break
                continue
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
        safe_json_write(job_dir / "assets.json", {"provider": "SerpApi Google Images", "assets": manifest})
        return manifest


class OllamaImageClient:
    """Try local Ollama text-to-image, then fall back to SearchApi."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def fetch(self, scenes: list[Scene], job_dir: Path) -> list[dict]:
        generated: list[dict] = []
        binary = shutil.which("ollama")
        model = __import__("os").environ.get("OLLAMA_IMAGE_MODEL", "x/z-image-turbo")
        timeout = int(__import__("os").environ.get("OLLAMA_IMAGE_TIMEOUT", "15"))
        if binary:
            try:
                installed = subprocess.run([binary, "list"], capture_output=True, text=True, timeout=5, check=False)
                model_ready = model.split(":", 1)[0] in installed.stdout
            except (OSError, subprocess.SubprocessError):
                model_ready = False
            if model_ready:
                out_dir = job_dir / "assets"
                out_dir.mkdir(parents=True, exist_ok=True)
                for index, scene in enumerate(scenes, start=1):
                    prompt = f"cinematic documentary photograph, landscape 16:9, {scene.visual_prompt or scene.heading}, no logos, no text, realistic lighting"
                    with tempfile.TemporaryDirectory(prefix="ollama-image-") as temp:
                        try:
                            subprocess.run([binary, "run", model, prompt], cwd=temp, capture_output=True, text=True, timeout=timeout, check=False)
                            candidates = sorted(Path(temp).glob("*.png")) + sorted(Path(temp).glob("*.jpg"))
                            if candidates:
                                path = out_dir / f"ollama_scene_{index:02d}{candidates[0].suffix.lower()}"
                                path.write_bytes(candidates[0].read_bytes()); path.chmod(0o600)
                                scene.asset_path = str(path)
                                scene.attribution = {"provider": "Ollama local image model", "model": model, "license_url": "https://ollama.com/blog/image-generation"}
                                generated.append({"scene": index, "local_path": str(path), **scene.attribution})
                        except (OSError, subprocess.SubprocessError):
                            continue
        missing = [scene for scene in scenes if not scene.asset_path or not Path(scene.asset_path).is_file()]
        if missing and self.settings.serpapi_key:
            fallback = SerpApiImageClient(self.settings).fetch(missing, job_dir)
            generated.extend(fallback)
        safe_json_write(job_dir / "assets.json", {"provider": "Ollama local with SearchApi fallback", "assets": generated})
        return generated


class HuggingFaceImageClient:
    """Generate correlated images through a hosted HF provider, then fall back."""

    API = "https://router.huggingface.co/hf-inference/models/"

    def __init__(self, settings: Settings):
        self.settings = settings

    def fetch(self, scenes: list[Scene], job_dir: Path) -> list[dict]:
        generated: list[dict] = []
        model = __import__("os").environ.get("HF_IMAGE_MODEL", "black-forest-labs/FLUX.1-schnell")
        if self.settings.hf_token:
            out_dir = job_dir / "assets"
            out_dir.mkdir(parents=True, exist_ok=True)
            for index, scene in enumerate(scenes, start=1):
                prompt = f"cinematic documentary photograph, landscape 16:9, {scene.visual_prompt or scene.heading}, no logos, no text, realistic lighting"
                try:
                    request = urllib.request.Request(
                        self.API + urllib.parse.quote(model, safe="/"),
                        data=json.dumps({"inputs": prompt, "parameters": {"width": 1344, "height": 768}}).encode(),
                        headers={"Authorization": f"Bearer {self.settings.hf_token}", "Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(request, timeout=180) as response:
                        data = response.read(20 * 1024 * 1024 + 1)
                    if not data.startswith(b"\x89PNG") and not data.startswith(b"\xff\xd8"):
                        continue
                    suffix = ".png" if data.startswith(b"\x89PNG") else ".jpg"
                    path = out_dir / f"hf_scene_{index:02d}{suffix}"
                    path.write_bytes(data); path.chmod(0o600)
                    scene.asset_path = str(path)
                    scene.attribution = {"provider": "Hugging Face Inference Provider", "model": model, "license_url": f"https://huggingface.co/{model}"}
                    generated.append({"scene": index, "local_path": str(path), **scene.attribution})
                except (OSError, ValueError, urllib.error.HTTPError):
                    continue
        missing = [scene for scene in scenes if not scene.asset_path or not Path(scene.asset_path).is_file()]
        if missing and self.settings.serpapi_key:
            generated.extend(SerpApiImageClient(self.settings).fetch(missing, job_dir))
        safe_json_write(job_dir / "assets.json", {"provider": "Hugging Face with SearchApi fallback", "assets": generated})
        return generated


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
