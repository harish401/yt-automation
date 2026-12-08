"""Checkpointed Tamil video generation with optional local visual backends.

The module deliberately keeps ComfyUI and LTX integrations optional.  When they
are not configured, the existing narration-driven vector renderer is used so a
job can still be tested without downloading a second model stack.
"""
from __future__ import annotations

import json
import asyncio
import logging
import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Settings
from .llm import OllamaClient
from .models import Scene
from .subtitles import build_srt
from .tts import PiperTTS, concatenate_wav, probe_duration

logger = logging.getLogger("mysterymind.tamil_video")


@dataclass(frozen=True)
class TamilVideoConfig:
    language: str = "ta-IN"
    comfyui_url: str = ""
    comfyui_workflow: Path | None = None
    ltx_command: str = ""
    ltx_api_key: str = ""
    ltx_api_url: str = "https://api.ltx.io"
    ltx_api_model: str = "ltx-2-5-fast"
    max_runtime_minutes: int = 110
    allow_demo_script: bool = False
    visual_backend: str = "auto"
    allow_vector_fallback: bool = False
    tts_backend: str = "auto"
    tts_voice: str = "Vani"
    tts_rate: int = 160
    topic: str = ""

    @classmethod
    def from_settings(cls, settings: Settings) -> "TamilVideoConfig":
        workflow = os.getenv("COMFYUI_WORKFLOW", "").strip()
        return cls(
            comfyui_url=os.getenv("COMFYUI_URL", "").strip().rstrip("/"),
            comfyui_workflow=Path(workflow).expanduser() if workflow else None,
            ltx_command=os.getenv("LTX_COMMAND", "").strip(),
            # LTX documents LTXV_API_KEY; LTX_KEY is accepted for the existing
            # local .env without ever printing the value.
            ltx_api_key=os.getenv("LTXV_API_KEY", "").strip() or os.getenv("LTX_KEY", "").strip(),
            ltx_api_url=os.getenv("LTX_API_URL", "https://api.ltx.io").strip().rstrip("/"),
            ltx_api_model=os.getenv("LTX_API_MODEL", "ltx-2-5-fast").strip(),
            max_runtime_minutes=max(5, int(os.getenv("TAMIL_MAX_RUNTIME_MINUTES", "110"))),
            allow_demo_script=os.getenv("TAMIL_ALLOW_DEMO_SCRIPT", "false").lower() in {"1", "true", "yes"},
            visual_backend=os.getenv("TAMIL_VISUAL_BACKEND", "auto").strip().lower(),
            allow_vector_fallback=os.getenv("TAMIL_ALLOW_VECTOR_FALLBACK", "false").lower() in {"1", "true", "yes"},
            tts_backend=os.getenv("TAMIL_TTS_BACKEND", "auto").strip().lower(),
            tts_voice=os.getenv("TAMIL_TTS_VOICE", "Vani").strip() or "Vani",
            tts_rate=max(80, min(240, int(os.getenv("TAMIL_TTS_RATE", "160")))),
            topic=os.getenv("TAMIL_TOPIC", "").strip(),
        )


class CheckpointStore:
    """Atomic JSON state so a paused machine can resume without repeating work."""

    def __init__(self, path: Path):
        self.path = path

    def read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"stage": "pending", "completed": {}, "updated_at": None}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Tamil job checkpoint is unreadable: {self.path}") from exc
        return payload if isinstance(payload, dict) else {"stage": "pending", "completed": {}}

    def write(self, payload: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        payload = dict(payload)
        payload["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass


class ComfyUIClient:
    """Small API adapter; workflow JSON is supplied by the user, never guessed."""

    def __init__(self, base_url: str, workflow: Path | None):
        self.base_url = base_url.rstrip("/")
        self.workflow = workflow

    def render(self, prompt: str, output_dir: Path, *, timeout: int = 1800) -> list[Path]:
        if not self.base_url or not self.workflow or not self.workflow.is_file():
            raise RuntimeError("ComfyUI requires COMFYUI_URL and an existing COMFYUI_WORKFLOW JSON")
        try:
            graph = json.loads(self.workflow.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"ComfyUI workflow is not valid JSON: {self.workflow}") from exc
        # A workflow may use {{PROMPT}} in any text node; no API key is put in the job.
        graph_text = json.dumps(graph, ensure_ascii=False).replace("{{PROMPT}}", prompt)
        graph = json.loads(graph_text)
        client_id = str(uuid.uuid4())
        payload = json.dumps({"prompt": graph, "client_id": client_id}).encode("utf-8")
        request = urllib.request.Request(self.base_url + "/prompt", data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                queued = json.loads(response.read().decode("utf-8"))
        except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
            raise RuntimeError("ComfyUI prompt submission failed") from exc
        prompt_id = queued.get("prompt_id")
        if not prompt_id:
            raise RuntimeError("ComfyUI did not return prompt_id")
        deadline = time.monotonic() + timeout
        history = {}
        while time.monotonic() < deadline:
            request = urllib.request.Request(self.base_url + "/history/" + str(prompt_id), headers={"Accept": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    history = json.loads(response.read().decode("utf-8"))
            except (OSError, urllib.error.URLError, json.JSONDecodeError):
                time.sleep(2)
                continue
            item = history.get(str(prompt_id)) or {}
            if item.get("status", {}).get("status_str") == "error":
                raise RuntimeError("ComfyUI workflow failed")
            if item.get("outputs"):
                output_dir.mkdir(parents=True, exist_ok=True)
                paths: list[Path] = []
                for node in item["outputs"].values():
                    for image in node.get("images", []):
                        filename = str(image.get("filename", ""))
                        if not filename:
                            continue
                        subfolder = str(image.get("subfolder", ""))
                        image_type = str(image.get("type", "output"))
                        query = urllib.parse.urlencode({"filename": filename, "subfolder": subfolder, "type": image_type})
                        destination = output_dir / Path(filename).name
                        with urllib.request.urlopen(self.base_url + "/view?" + query, timeout=60) as response:
                            destination.write_bytes(response.read())
                        paths.append(destination)
                if paths:
                    return paths
            time.sleep(2)
        raise RuntimeError("ComfyUI render timed out")


class LTXApiClient:
    """Official asynchronous LTX API adapter (text-to-video)."""

    def __init__(self, api_key: str, base_url: str = "https://api.ltx.io", model: str = "ltx-2-5-fast"):
        if not api_key:
            raise RuntimeError("LTX API key is missing; set LTXV_API_KEY in .env")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

    def render(self, prompt: str, output: Path, *, duration: int = 8, resolution: str = "1920x1080", timeout: int = 3600) -> Path:
        payload = json.dumps({
            "prompt": prompt[:5000],
            "model": self.model,
            "duration": max(1, int(duration)),
            "resolution": resolution,
            "fps": 24,
            "generate_audio": False,
        }).encode("utf-8")
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())}
        request = urllib.request.Request(self.base_url + "/v2/text-to-video", data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                submitted = json.loads(response.read().decode("utf-8"))
        except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
            raise RuntimeError("LTX API submission failed; check the key, model, and account credits") from exc
        job_id = submitted.get("id")
        if not job_id:
            raise RuntimeError("LTX API did not return a job id")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status_request = urllib.request.Request(self.base_url + "/v2/text-to-video/" + str(job_id), headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"})
            try:
                with urllib.request.urlopen(status_request, timeout=60) as response:
                    status = json.loads(response.read().decode("utf-8"))
            except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
                raise RuntimeError("LTX API status request failed") from exc
            state = str(status.get("status", "")).lower()
            if state == "completed":
                video_url = ((status.get("result") or {}).get("video_url"))
                if not video_url:
                    raise RuntimeError("LTX completed without a result.video_url")
                output.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with urllib.request.urlopen(str(video_url), timeout=180) as response:
                        output.write_bytes(response.read())
                except (OSError, urllib.error.URLError) as exc:
                    raise RuntimeError("LTX video download failed") from exc
                return output
            if state in {"failed", "error", "cancelled"}:
                detail = status.get("error") or status.get("message") or state
                raise RuntimeError(f"LTX video job failed: {detail}")
            time.sleep(5)
        raise RuntimeError("LTX video job timed out")


class MacTamilTTS:
    """Use the installed macOS Tamil system voice without an external model."""

    def __init__(self, voice: str = "Vani", rate: int = 160):
        self.voice = voice
        self.rate = rate
        self.say = shutil.which("say")
        if not self.say:
            raise RuntimeError("macOS `say` is unavailable; install a Tamil Piper voice or run on macOS")
        probe = subprocess.run([self.say, "-v", "?"], capture_output=True, text=True, timeout=20, check=False)
        if not any(line.split()[0] == voice for line in probe.stdout.splitlines() if line.split()):
            raise RuntimeError(f"macOS Tamil voice {voice!r} is not installed")

    def synthesize_scene(self, text: str, output: Path) -> float:
        output.parent.mkdir(parents=True, exist_ok=True)
        # Sentence-level synthesis gives Vani a natural pause instead of one
        # uninterrupted article-like read.
        parts = [part.strip() for part in re.split(r"(?<=[.!?।])\s+", text) if part.strip()] or [text]
        wav_parts: list[Path] = []
        for index, part in enumerate(parts, start=1):
            aiff = output.with_name(f"{output.stem}.part{index:02d}.aiff")
            wav = output.with_name(f"{output.stem}.part{index:02d}.wav")
            try:
                spoken = subprocess.run([self.say, "-v", self.voice, "-r", str(self.rate), "-o", str(aiff), part], capture_output=True, text=True, timeout=300, check=False)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("macOS Tamil TTS exceeded five minutes") from exc
            if spoken.returncode or not aiff.is_file():
                raise RuntimeError(f"macOS Tamil TTS failed: {spoken.stderr[-800:]}")
            converted = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(aiff), "-ar", "22050", "-ac", "1", "-c:a", "pcm_s16le", str(wav)], capture_output=True, text=True, timeout=300, check=False)
            if converted.returncode or not wav.is_file():
                raise RuntimeError(f"Could not convert macOS Tamil TTS audio: {converted.stderr[-800:]}")
            aiff.unlink(missing_ok=True)
            wav_parts.append(wav)
        concatenate_wav(wav_parts, output)
        for wav in wav_parts:
            wav.unlink(missing_ok=True)
        return probe_duration(output)


class EdgeTamilTTS:
    """Microsoft neural Tamil voice through the edge-tts client."""

    def __init__(self, voice: str = "ta-IN-ValluvarNeural", rate: int = 160):
        self.voice = voice
        self.rate = rate
        try:
            import edge_tts  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("edge-tts is not installed; install the tamil extra") from exc

    def synthesize_scene(self, text: str, output: Path) -> float:
        import edge_tts
        output.parent.mkdir(parents=True, exist_ok=True)
        mp3_parts: list[Path] = []
        parts = [part.strip() for part in re.split(r"(?<=[.!?।…])\s+", text) if part.strip()] or [text]
        for index, part in enumerate(parts, start=1):
            mp3 = output.with_name(f"{output.stem}.part{index:02d}.mp3")
            rate = f"{self.rate - 200:+d}%"
            communicate = edge_tts.Communicate(part, self.voice, rate=rate)
            try:
                asyncio.run(communicate.save(str(mp3)))
            except Exception as exc:
                raise RuntimeError(f"Edge Tamil TTS failed for voice {self.voice}") from exc
            if not mp3.is_file():
                raise RuntimeError("Edge Tamil TTS returned no audio")
            mp3_parts.append(mp3)
        concat = output.with_name(f"{output.stem}.edge-concat.txt")
        concat.write_text("\n".join(f"file '{path.resolve()}'" for path in mp3_parts) + "\n", encoding="utf-8")
        merged = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-ar", "22050", "-ac", "1", "-c:a", "pcm_s16le", str(output)], capture_output=True, text=True, timeout=300, check=False)
        if merged.returncode or not output.is_file():
            raise RuntimeError(f"Could not merge Edge Tamil TTS audio: {merged.stderr[-800:]}")
        concat.unlink(missing_ok=True)
        for part in mp3_parts:
            part.unlink(missing_ok=True)
        return probe_duration(output)


class TamilVideoJob:
    STAGES = ("script", "tts", "visuals", "mux", "qa")

    def __init__(self, settings: Settings, job_id: str, *, config: TamilVideoConfig | None = None):
        self.settings = settings
        self.job_id = job_id
        self.config = config or TamilVideoConfig.from_settings(settings)
        self.work_dir = settings.output_dir / "tamil" / job_id
        self.checkpoint = CheckpointStore(self.work_dir / "checkpoint.json")

    def _budget_guard(self, deadline: float, state: dict[str, Any]) -> bool:
        if time.monotonic() < deadline:
            return False
        state.update({"status": "paused_for_budget", "stage": state.get("stage", "pending"), "resume_required": True, "reason": "runtime budget reached; resume this job after the host is available"})
        self.checkpoint.write(state)
        logger.warning("Tamil job paused at checkpoint", extra={"job_id": self.job_id, "stage": state["stage"]})
        return True

    def _demo_script(self) -> dict[str, Any]:
        return {
            "title": "தமிழில் அறிவியல்: உங்கள் நாளை மாற்றும் ஐந்து சிறு உண்மைகள்",
            "description": "உலகத்தைப் புரிந்துகொள்ள உதவும் ஐந்து சுருக்கமான அறிவியல் உண்மைகள்.",
            "scenes": [
                {"heading": "கேள்வி", "narration": "நாம் தினமும் பார்க்கும் உலகத்தில் மறைந்திருக்கும் ஆச்சரியங்கள் என்ன?", "visual_prompt": "curious presenter, colorful question mark, cinematic science background", "search_terms": "science mystery"},
                {"heading": "ஒளி", "narration": "சூரிய ஒளி பூமியை அடைய சுமார் எட்டு நிமிடங்கள் ஆகிறது.", "visual_prompt": "sun rays travelling to Earth, animated orbit lines, glowing particles", "search_terms": "sun earth light"},
                {"heading": "மூளை", "narration": "மனித மூளை தூங்கும் போதும் தகவல்களை ஒழுங்குபடுத்திக் கொண்டே இருக்கும்.", "visual_prompt": "glowing human brain, neural connections, moving data particles", "search_terms": "brain neurons"},
                {"heading": "ஆழ்கடல்", "narration": "ஆழ்கடலில் இன்னும் முழுமையாக அறியப்படாத உயிரினங்கள் உள்ளன.", "visual_prompt": "deep ocean, bioluminescent creatures, camera slowly descending", "search_terms": "deep ocean"},
                {"heading": "முடிவு", "narration": "அறிவியல் என்பது பதில்களை மட்டும் அல்ல, நல்ல கேள்விகளையும் தேடுவது.", "visual_prompt": "confident presenter, constellation and checklist, warm sunrise", "search_terms": "science conclusion"},
            ],
        }

    def _generate_script(self) -> dict[str, Any]:
        topic_instruction = f"Topic: {self.config.topic}\n" if self.config.topic else "Choose one clear, source-grounded current-interest topic.\n"
        prompt = (
            "Create a 5-scene Tamil documentary short in JSON only. Use natural conversational spoken Tamil, not a written article.\n"
            + topic_instruction
            + "Schema: {title, description, scenes:[{heading,narration,visual_prompt,search_terms}]}\n"
            + "Open with a strong 2-second hook, then build suspense, explain what is confirmed, and close with a memorable takeaway. "
            "Each narration must use short spoken sentences, natural pauses, and occasional questions. Avoid repetitive formal phrases. "
            "visual_prompt and search_terms must be concise English descriptions of concrete footage (not abstract words). "
            "Do not invent precise statistics, names, motives, or outcomes; if the topic is developing, say it is developing."
        )
        try:
            return OllamaClient(self.settings).generate_json(prompt, temperature=0.35, num_predict=2200, purpose="tamil_video_script", job_id=self.job_id)
        except RuntimeError:
            if self.config.allow_demo_script:
                logger.warning("Ollama unavailable; using explicit demo Tamil script", extra={"job_id": self.job_id})
                return self._demo_script()
            raise

    @staticmethod
    def _scenes(payload: dict[str, Any]) -> list[Scene]:
        raw = payload.get("scenes")
        if not isinstance(raw, list) or not raw:
            raise RuntimeError("Tamil script must contain a non-empty scenes array")
        scenes: list[Scene] = []
        for index, item in enumerate(raw, start=1):
            if not isinstance(item, dict) or not str(item.get("narration", "")).strip():
                raise RuntimeError(f"Tamil scene {index} has no narration")
            scenes.append(Scene(
                heading=str(item.get("heading") or f"காட்சி {index}"),
                narration=str(item["narration"]).strip(),
                visual_prompt=str(item.get("visual_prompt") or "cinematic documentary illustration with moving objects"),
                search_terms=str(item.get("search_terms") or "documentary"),
                source_ids=[],
            ))
        return scenes

    def _run_tts(self, scenes: list[Scene], state: dict[str, Any]) -> tuple[Path, list[float]]:
        backend = self.config.tts_backend
        if backend in {"edge", "edge_tts"}:
            tts = EdgeTamilTTS(self.config.tts_voice, self.config.tts_rate)
            paths, durations = [], []
            audio_dir = self.work_dir / "audio" / "scenes"
            for index, scene in enumerate(scenes, start=1):
                path = audio_dir / f"scene_{index:02d}.wav"
                duration = tts.synthesize_scene(scene.narration, path)
                paths.append(path)
                durations.append(duration)
        elif backend == "macos_say" or (backend == "auto" and not self._piper_voice_is_tamil() and shutil.which("say")):
            tts = MacTamilTTS(self.config.tts_voice, self.config.tts_rate)
            paths, durations = [], []
            audio_dir = self.work_dir / "audio" / "scenes"
            for index, scene in enumerate(scenes, start=1):
                path = audio_dir / f"scene_{index:02d}.wav"
                duration = tts.synthesize_scene(scene.narration, path)
                paths.append(path)
                durations.append(duration)
        else:
            self._require_tamil_voice()
            paths, durations = PiperTTS(self.settings).synthesize(scenes, self.work_dir, job_id=self.job_id)
        audio = self.work_dir / "audio" / "narration.wav"
        concatenate_wav(paths, audio)
        elapsed = 0.0
        for scene, duration in zip(scenes, durations):
            scene.start, scene.end = elapsed, elapsed + duration
            elapsed = scene.end
        state["completed"]["tts"] = {"audio": str(audio), "durations": durations, "voice_model": self._configured_voice_id()}
        return audio, durations

    def _configured_voice_id(self) -> str:
        if self.config.tts_backend in {"edge", "edge_tts"}:
            return f"edge:{self.config.tts_voice}"
        if self.config.tts_backend == "macos_say" or (self.config.tts_backend == "auto" and not self._piper_voice_is_tamil() and shutil.which("say")):
            return f"macos:{self.config.tts_voice}"
        return str(self.settings.piper_model_path)

    def _piper_voice_is_tamil(self) -> bool:
        metadata_path = Path(str(self.settings.piper_model_path) + ".json")
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        language = metadata.get("language") if isinstance(metadata, dict) else {}
        code = str(language.get("code", "")).lower() if isinstance(language, dict) else ""
        name = str(language.get("name_english", "")).lower() if isinstance(language, dict) else ""
        return code.startswith("ta") or "tamil" in name

    def _require_tamil_voice(self) -> None:
        """Never synthesize Tamil text with an English Piper checkpoint."""
        model = self.settings.piper_model_path
        metadata_path = Path(str(model) + ".json")
        if not metadata_path.is_file():
            raise RuntimeError(f"Tamil TTS requires Piper metadata beside the model: {metadata_path}")
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Piper model metadata is unreadable: {metadata_path}") from exc
        language = metadata.get("language") if isinstance(metadata, dict) else {}
        code = str(language.get("code", "")).lower() if isinstance(language, dict) else ""
        name = str(language.get("name_english", "")).lower() if isinstance(language, dict) else ""
        if not (code.startswith("ta") or "tamil" in name):
            raise RuntimeError(
                f"Configured Piper voice is not Tamil ({code or name or 'unknown'}): {model}. "
                "Set PIPER_MODEL_PATH to a ta_IN/ta voice model and provide its exact MODEL_CARD."
            )

    def _write_subtitles(self, scenes: list[Scene]) -> Path:
        subtitle = self.work_dir / "captions.srt"
        build_srt(scenes, subtitle)
        return subtitle

    @staticmethod
    def _stock_query(scene: Scene) -> str:
        """Turn Tamil scene metadata into a safe English stock-search query."""
        text = " ".join((scene.heading, scene.narration, scene.visual_prompt, scene.search_terms)).lower()
        terms: list[str] = []
        mapping = {
            "வீட": "home neighborhood",
            "மக்கள்": "people community",
            "தலைமுறை": "young people city",
            "நகர": "city street",
            "கூட்ட": "crowd community",
            "விளையாட்டு": "sports competition",
            "போட்டி": "sports competition",
            "இணையம்": "internet technology",
            "தொலைபேசி": "smartphone communication",
            "வாழ்வியல்": "daily life people",
            "புலி": "tiger wildlife",
            "வண்டலூர்": "Vandalur tiger Chennai",
            "காப்பகம்": "wildlife rescue centre",
            "சூரிய": "sun sunrise",
            "கடல்": "ocean underwater",
            "மழை": "rain weather",
        }
        for source, target in mapping.items():
            if source in text and target not in terms:
                terms.append(target)
        ascii_words = [word for word in text.split() if word.isascii() and word.isalpha() and len(word) > 2]
        terms.extend(word for word in ascii_words[:4] if word not in terms)
        return " ".join(terms[:5]) or "documentary people city"

    def _hybrid_visuals(self, scenes: list[Scene], audio: Path, subtitle: Path) -> Path:
        """Use only downloaded stock video clips plus FFmpeg motion/captions."""
        from .pixabay import PixabayClient
        from .stock_assets import PexelsClient
        from .rendering import FFmpegRenderer

        for scene in scenes:
            scene.search_terms = self._stock_query(scene)
        manifest: list[dict[str, Any]] = []
        if self.settings.stock_provider in {"pixabay", "auto"} and self.settings.pixabay_api_key:
            manifest.extend(PixabayClient(self.settings).fetch(scenes, self.work_dir))
        if self.settings.stock_provider in {"pexels", "auto"} and self.settings.pexels_api_key:
            manifest.extend(PexelsClient(self.settings).fetch(scenes, self.work_dir))
        missing = [index for index, scene in enumerate(scenes, start=1) if not scene.asset_path or Path(scene.asset_path).suffix.lower() != ".mp4"]
        if missing:
            raise RuntimeError(f"Hybrid mode found no licensed stock video for scene(s) {missing}; no vector fallback was used")
        safe_manifest = self.work_dir / "hybrid-assets.json"
        safe_manifest.write_text(json.dumps({"backend": "hybrid_stock_ffmpeg", "assets": manifest}, ensure_ascii=False, indent=2), encoding="utf-8")
        output = self.work_dir / "hybrid-visuals.mp4"
        # Hybrid Shorts already have real stock footage.  Do not place the
        # editorial white source-card/black board overlay over those clips;
        # captions remain, while the footage gets the renderer's subtle
        # camera motion and cross-scene dissolves.
        FFmpegRenderer(editorial_enabled=False, overlay_scene_cards=False).render(
            scenes, audio, subtitle, output, self.work_dir, "tamil-documentary", job_id=self.job_id
        )
        return output

    def _visuals(self, scenes: list[Scene], audio: Path, subtitle: Path) -> Path:
        backend = self.config.visual_backend
        if backend == "hybrid":
            return self._hybrid_visuals(scenes, audio, subtitle)
        if backend == "comfyui" or (backend == "auto" and self.config.comfyui_url):
            if not self.config.comfyui_url or not self.config.comfyui_workflow:
                raise RuntimeError("Tamil production visual backend is ComfyUI, but COMFYUI_URL/COMFYUI_WORKFLOW is not configured")
            client = ComfyUIClient(self.config.comfyui_url, self.config.comfyui_workflow)
            images: list[str] = []
            for index, scene in enumerate(scenes, start=1):
                paths = client.render(scene.visual_prompt, self.work_dir / "visuals" / f"scene_{index:02d}")
                images.extend(str(path) for path in paths)
            manifest = self.work_dir / "visuals" / "images.txt"
            manifest.write_text("\n".join(images) + "\n", encoding="utf-8")
            (self.work_dir / "visuals.json").write_text(json.dumps({"backend": "comfyui", "images": images}, ensure_ascii=False, indent=2), encoding="utf-8")
            return manifest
        # API generation is an explicit opt-in because each request may spend
        # account credits; merely storing a key must never trigger a charge.
        elif backend in {"ltx_api", "api"}:
            client = LTXApiClient(self.config.ltx_api_key, self.config.ltx_api_url, self.config.ltx_api_model)
            videos: list[str] = []
            for index, scene in enumerate(scenes, start=1):
                path = self.work_dir / "visuals" / f"scene_{index:02d}.mp4"
                client.render(
                    f"Cinematic documentary shot. {scene.visual_prompt}. Natural camera motion, realistic lighting, no captions, no logos.",
                    path,
                    duration=max(1, min(8, round(scene.end - scene.start))),
                )
                videos.append(str(path))
            manifest = self.work_dir / "visuals" / "videos.txt"
            manifest.write_text("\n".join(f"file '{Path(path).resolve()}'" for path in videos) + "\n", encoding="utf-8")
            return manifest
        elif backend == "ltx" or (backend == "auto" and self.config.ltx_command):
            command = shlex.split(self.config.ltx_command)
            if not command:
                raise RuntimeError("LTX_COMMAND is empty")
            output = self.work_dir / "visuals" / "ltx.mp4"
            output.parent.mkdir(parents=True, exist_ok=True)
            completed = subprocess.run(command + ["--output", str(output), "--prompt", " ".join(scene.visual_prompt for scene in scenes)], capture_output=True, text=True, timeout=3600, check=False)
            if completed.returncode or not output.is_file():
                raise RuntimeError(f"LTX render failed: {completed.stderr[-1000:]}")
        elif backend == "auto" and self.config.allow_vector_fallback:
            from .dynamic_documentary import DynamicDocumentaryRenderer
            from .semantic_scene_planner import SemanticScenePlanner
            # The Tamil script has already been generated by Ollama. Avoid a
            # second network/model call here; deterministic planning uses each
            # scene's English visual_prompt to choose concrete vector assets.
            DynamicDocumentaryRenderer(planner=SemanticScenePlanner(), render_style="tamil_documentary").render(scenes, audio, subtitle, self.work_dir / "vector-visuals.mp4", self.work_dir, "science", job_id=self.job_id)
            return self.work_dir / "vector-visuals.mp4"
        else:
            raise RuntimeError(
                "Tamil production requires ComfyUI, LTX API, or an LTX wrapper. Configure COMFYUI_URL + COMFYUI_WORKFLOW, "
                "LTXV_API_KEY, or LTX_COMMAND. Vector fallback is disabled by default; set TAMIL_ALLOW_VECTOR_FALLBACK=true only for a smoke test."
            )
        return self.work_dir / "visuals" / "ltx.mp4"

    def _mux(self, visual: Path, audio: Path) -> Path:
        """Attach narration to an LTX/vector video or a ComfyUI image manifest."""
        output = self.work_dir / "episode.mp4"
        if visual.name == "images.txt":
            lines = [line.strip() for line in visual.read_text(encoding="utf-8").splitlines() if line.strip()]
            if not lines:
                raise RuntimeError("ComfyUI produced no images")
            # One still per scene is intentional: image generation is optional and
            # this manifest is replaced by the user's workflow output when present.
            concat = self.work_dir / "visuals" / "concat.txt"
            duration = max(1.0, probe_duration(audio) / len(lines))
            concat.write_text("\n".join(f"file '{Path(path).resolve()}'\nduration {duration:.3f}" for path in lines) + f"\nfile '{Path(lines[-1]).resolve()}'\n", encoding="utf-8")
            video_input = ["-f", "concat", "-safe", "0", "-i", str(concat)]
        elif visual.name == "videos.txt":
            if not visual.is_file() or not visual.read_text(encoding="utf-8").strip():
                raise RuntimeError("LTX produced no scene videos")
            video_input = ["-f", "concat", "-safe", "0", "-i", str(visual)]
        else:
            if not visual.is_file():
                raise RuntimeError(f"Visual backend did not create a video: {visual}")
            video_input = ["-i", str(visual)]
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *video_input, "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(output)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=3600, check=False)
        if result.returncode or not output.is_file():
            raise RuntimeError(f"FFmpeg Tamil mux failed: {result.stderr[-1500:]}")
        return output

    def run(self, *, resume: bool = True) -> dict[str, Any]:
        self.settings.ensure_dirs()
        self.work_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        state = self.checkpoint.read() if resume else {"stage": "pending", "completed": {}}
        state.setdefault("completed", {})
        previous_error = str(state.get("error", ""))
        if resume and "insufficient_funds_error" in previous_error and os.getenv("LTX_ALLOW_RETRY_AFTER_FUNDS", "false").lower() not in {"1", "true", "yes"}:
            raise RuntimeError("Previous LTX attempt was blocked by insufficient funds; add LTX credits before retrying, or set LTX_ALLOW_RETRY_AFTER_FUNDS=true to explicitly retry")
        old_visual = str(state.get("completed", {}).get("visuals", {}).get("path", ""))
        if old_visual.endswith("vector-visuals.mp4") and not self.config.allow_vector_fallback:
            # A previous smoke test must not be mistaken for a production
            # ComfyUI/LTX result after strict mode is enabled.
            for key in ("visuals", "mux", "qa"):
                state["completed"].pop(key, None)
            state["stage"] = "visuals"
        old_voice = str(state.get("completed", {}).get("tts", {}).get("voice_model", ""))
        if "tts" in state["completed"] and old_voice != self._configured_voice_id():
            # Do not reuse narration synthesized by a different (possibly
            # English) voice after a Tamil model is configured.
            for key in ("tts", "visuals", "mux", "qa"):
                state["completed"].pop(key, None)
            state["stage"] = "tts"
        state["job_id"] = self.job_id
        state["status"] = "running"
        state.pop("error", None)
        state["runtime_budget_minutes"] = self.config.max_runtime_minutes
        deadline = time.monotonic() + self.config.max_runtime_minutes * 60
        try:
            if "script" not in state["completed"]:
                state["stage"] = "script"
                payload = self._generate_script()
                (self.work_dir / "script.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                state["completed"]["script"] = {"path": str(self.work_dir / "script.json")}
                self.checkpoint.write(state)
            payload = json.loads((self.work_dir / "script.json").read_text(encoding="utf-8"))
            scenes = self._scenes(payload)
            if self._budget_guard(deadline, state): return state
            if "tts" not in state["completed"]:
                state["stage"] = "tts"
                audio, _ = self._run_tts(scenes, state)
                subtitle = self._write_subtitles(scenes)
                state["completed"]["tts"]["subtitle"] = str(subtitle)
                self.checkpoint.write(state)
            else:
                audio = Path(state["completed"]["tts"]["audio"])
                subtitle = Path(state["completed"]["tts"]["subtitle"])
                elapsed = 0.0
                for scene, duration in zip(scenes, state["completed"]["tts"].get("durations", [])):
                    scene.start, scene.end = elapsed, elapsed + float(duration)
                    elapsed = scene.end
            if self._budget_guard(deadline, state): return state
            if "visuals" not in state["completed"]:
                state["stage"] = "visuals"
                visual = self._visuals(scenes, audio, subtitle)
                state["completed"]["visuals"] = {"path": str(visual)}
                self.checkpoint.write(state)
            visual = Path(state["completed"]["visuals"]["path"])
            if self._budget_guard(deadline, state): return state
            if "mux" not in state["completed"]:
                state["stage"] = "mux"
                output = self._mux(visual, audio)
                state["completed"]["mux"] = {"path": str(output)}
                self.checkpoint.write(state)
            output = Path(state["completed"]["mux"]["path"])
            if self._budget_guard(deadline, state): return state
            state["stage"] = "qa"
            state["completed"]["qa"] = {"duration_seconds": probe_duration(output)}
            state.update({"stage": "complete", "status": "complete", "output": str(output), "resume_required": False})
            self.checkpoint.write(state)
            return state
        except Exception as exc:
            state.update({"status": "failed", "error": str(exc), "resume_required": False})
            self.checkpoint.write(state)
            raise


__all__ = ["TamilVideoConfig", "CheckpointStore", "ComfyUIClient", "TamilVideoJob"]
