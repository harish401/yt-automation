from __future__ import annotations

import json
import logging
import os
import re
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
        variant_count = max(1, min(6, int(os.getenv("POLLINATIONS_VARIANTS_PER_SCENE", "4"))))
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


class PollinationsImageClient:
    """Generate one correlated documentary image per scene via Pollinations."""

    API = "https://gen.pollinations.ai/image/"

    def __init__(self, settings: Settings):
        self.settings = settings

    def fetch(self, scenes: list[Scene], job_dir: Path) -> list[dict]:
        if not self.settings.pollinations_api_key:
            return []
        out_dir = job_dir / "assets"
        out_dir.mkdir(parents=True, exist_ok=True)
        manifest: list[dict] = []
        variant_count = max(1, min(6, int(os.getenv("POLLINATIONS_VARIANTS_PER_SCENE", "4"))))
        for index, scene in enumerate(scenes, start=1):
            # Generate clean plate imagery.  Scene headings often contain the
            # episode title, so explicitly ban typography/posters/UI; captions
            # are added later from the narration SRT, never baked into artwork.
            raw_subject = scene.visual_prompt or scene.heading
            # Keep only semantic keywords from the LLM's title-like prompt.
            # Passing the full episode title makes image models draw a broken
            # title card instead of a usable scene plate.
            if "about" in raw_subject.lower():
                raw_subject = raw_subject.split("about", 1)[1]
            raw_subject = raw_subject.split(",", 1)[0]
            stop = {"the", "story", "behind", "why", "it", "matters", "now", "original", "documentary"}
            keywords = [word for word in re.findall(r"[A-Za-z0-9]+", raw_subject) if word.lower() not in stop]
            subject = " ".join(keywords[:6]) or "the narrated topic"
            attribution: dict[str, object] = {}
            for variant in range(1, variant_count + 1):
                shot = (
                    "wide establishing environment with relevant infrastructure"
                    if variant % 4 == 1 else
                    "close-up of relevant tools, screens, and physical details"
                    if variant % 4 == 2 else
                    "people actively investigating the situation in a real workplace"
                    if variant % 4 == 3 else
                    "overhead view showing the surrounding system and connections"
                )
                prompt = (
                    f"cinematic real-world documentary photograph, landscape 16:9, "
                    f"{shot} related to {subject}, shot {variant} of {variant_count}, realistic lighting, "
                    "clean visual plate, no words, no letters, no typography, no captions, "
                    "no title card, no poster, no logo, no watermark, no user interface"
                )
                try:
                    query = urllib.parse.urlencode({"model": "flux", "width": 1344, "height": 768, "nologo": "true", "seed": index * 100 + variant})
                    url = self.API + urllib.parse.quote(prompt, safe="") + "?" + query
                    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.settings.pollinations_api_key}", "User-Agent": "MysteryMindAI/0.1"})
                    with urllib.request.urlopen(req, timeout=180) as response:
                        data = response.read(20 * 1024 * 1024 + 1)
                    if len(data) < 10_000 or not data.startswith((b"\x89PNG", b"\xff\xd8")):
                        continue
                    suffix = ".png" if data.startswith(b"\x89PNG") else ".jpg"
                    suffix_name = "" if variant == 1 else f"_v{variant:02d}"
                    path = out_dir / f"pollinations_scene_{index:02d}{suffix_name}{suffix}"
                    path.write_bytes(data); path.chmod(0o600)
                    if variant == 1:
                        scene.asset_path = str(path)
                        attribution = {"provider": "Pollinations AI", "model": "flux", "prompt": prompt, "asset_url": url, "license_url": "https://pollinations.ai/terms", "variants": variant_count}
                        scene.attribution = attribution
                    manifest.append({"scene": index, "variant": variant, "local_path": str(path), **attribution})
                except (OSError, ValueError, urllib.error.HTTPError):
                    continue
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
                    prompt = (
                        f"cinematic documentary photograph, landscape 16:9, "
                        f"{scene.visual_prompt or scene.heading}, realistic lighting, "
                        "clean visual plate, no words, no letters, no typography, no captions, "
                        "no title card, no poster, no logo, no watermark, no user interface"
                    )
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

    def __init__(self, settings: Settings):
        self.settings = settings

    def fetch(self, scenes: list[Scene], job_dir: Path) -> list[dict]:
        generated: list[dict] = []
        model = __import__("os").environ.get("HF_IMAGE_MODEL", "black-forest-labs/FLUX.1-schnell")
        if self.settings.hf_token:
            out_dir = job_dir / "assets"
            out_dir.mkdir(parents=True, exist_ok=True)
            for index, scene in enumerate(scenes, start=1):
                prompt = (
                    f"cinematic documentary photograph, landscape 16:9, "
                    f"{scene.visual_prompt or scene.heading}, realistic lighting, "
                    "clean visual plate, no words, no letters, no typography, no captions, "
                    "no title card, no poster, no logo, no watermark, no user interface"
                )
                try:
                    # HF moved provider-backed image routing away from the
                    # retired /hf-inference/models endpoint. The SDK selects
                    # a live provider (fal-ai/replicate/etc.) and returns a
                    # PIL image, while still sending the token through the
                    # Instabox HTTPS proxy.
                    from huggingface_hub import InferenceClient
                    from io import BytesIO
                    image = InferenceClient(provider="auto", api_key=self.settings.hf_token).text_to_image(
                        prompt, model=model, width=1344, height=768
                    )
                    buffer = BytesIO()
                    image.save(buffer, format="PNG")
                    data = buffer.getvalue()
                    suffix = ".png"
                    path = out_dir / f"hf_scene_{index:02d}{suffix}"
                    path.write_bytes(data); path.chmod(0o600)
                    scene.asset_path = str(path)
                    scene.attribution = {"provider": "Hugging Face Inference Provider", "model": model, "license_url": f"https://huggingface.co/{model}"}
                    generated.append({"scene": index, "local_path": str(path), **scene.attribution})
                except (OSError, ValueError, urllib.error.HTTPError, ImportError) as exc:
                    logger.warning("Hugging Face image request failed; trying fallback", extra={"stage": "assets", "event": "asset_provider_fallback", "error": type(exc).__name__, "status": getattr(exc, "code", None)})
                    continue
        missing = [scene for scene in scenes if not scene.asset_path or not Path(scene.asset_path).is_file()]
        # Provider auth/credit failures should still produce real, licensed
        # visuals. Commons is keyless and works from the box network.
        if missing:
            generated.extend(WikimediaImageClient(self.settings).fetch(missing, job_dir))
            missing = [scene for scene in scenes if not scene.asset_path or not Path(scene.asset_path).is_file()]
        if missing and self.settings.serpapi_key:
            generated.extend(SerpApiImageClient(self.settings).fetch(missing, job_dir))
        safe_json_write(job_dir / "assets.json", {"provider": "Hugging Face with SearchApi fallback", "assets": generated})
        return generated


class WikimediaImageClient:
    """Fetch one relevant, attribution-ready image per scene from Commons."""

    API = "https://commons.wikimedia.org/w/api.php"

    def __init__(self, settings: Settings):
        self.settings = settings

    def fetch(self, scenes: list[Scene], job_dir: Path) -> list[dict]:
        asset_dir = job_dir / "assets"
        asset_dir.mkdir(parents=True, exist_ok=True)
        manifest: list[dict] = []
        for index, scene in enumerate(scenes, start=1):
            if scene.asset_path and Path(scene.asset_path).is_file():
                continue
            query = (scene.search_terms or scene.visual_prompt or scene.heading)[:120]
            try:
                params = urllib.parse.urlencode({"action":"query","format":"json","generator":"search","gsrsearch":query,"gsrnamespace":6,"gsrlimit":5,"prop":"imageinfo","iiprop":"url|extmetadata","iiurlwidth":1600})
                req = urllib.request.Request(self.API + "?" + params, headers={"User-Agent":"MysteryMindAI/0.1 (video generator)"})
                with urllib.request.urlopen(req, timeout=30) as response:
                    pages = json.loads(response.read(2_000_000).decode()).get("query", {}).get("pages", {})
                page = next(iter(pages.values()), None)
                info = (page or {}).get("imageinfo", [{}])[0]
                url = info.get("thumburl") or info.get("url")
                if not url or not url.startswith("https://"):
                    continue
                req = urllib.request.Request(url, headers={"User-Agent":"MysteryMindAI/0.1"})
                with urllib.request.urlopen(req, timeout=45) as response:
                    data = response.read(20 * 1024 * 1024 + 1)
                if len(data) < 10_000 or not data.startswith((b"\x89PNG", b"\xff\xd8", b"RIFF")):
                    continue
                path = asset_dir / f"commons_scene_{index:02d}.jpg"
                path.write_bytes(data); path.chmod(0o600)
                meta = info.get("extmetadata", {})
                artist = meta.get("Artist", {}).get("value", "Unknown")
                source = "https://commons.wikimedia.org/wiki/" + urllib.parse.quote((page or {}).get("title", "").replace(" ", "_"))
                scene.asset_path = str(path)
                scene.attribution = {"provider":"Wikimedia Commons","query":query,"source_url":source,"asset_url":url,"artist":artist,"license_url":"https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside Wikimedia"}
                manifest.append({"scene":index,"local_path":str(path),**scene.attribution})
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
        return manifest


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
