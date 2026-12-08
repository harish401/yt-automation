from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any

from .config import Settings
from .utils import parse_json_response


logger = logging.getLogger("mysterymind.ollama")


class OllamaClient:
    def __init__(self, settings: Settings, timeout: float = 600):
        self.settings = settings
        self.timeout = timeout

    def list_models(self) -> list[str]:
        request = urllib.request.Request(self.settings.ollama_url + "/api/tags", headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=4) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Ollama is not reachable at {self.settings.ollama_url}; start Ollama and verify the HTTP endpoint") from exc
        return [str(item.get("name", "")) for item in payload.get("models", []) if item.get("name")]

    def ensure_model(self) -> None:
        names = self.list_models()
        configured = self.settings.ollama_model
        if configured not in names and not any(name.split(":")[0] == configured.split(":")[0] for name in names):
            raise RuntimeError(f"Ollama model {configured!r} is not installed. Choose an installed model or run `ollama pull {configured}` after reviewing available disk space.")

    def generate_json(
        self,
        prompt: str,
        *,
        temperature: float = 0.25,
        num_predict: int = 5000,
        purpose: str = "json_generation",
        job_id: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_model()
        payload = {
            "model": self.settings.ollama_model,
            "prompt": prompt,
            "stream": True,
            "format": "json",
            # Qwen3 supports Ollama's top-level `think` switch. Keep reasoning
            # tokens out of the same output budget used for the JSON document.
            "think": False,
            "options": {"temperature": temperature, "num_ctx": 8192, "num_predict": num_predict},
        }
        request = urllib.request.Request(
            self.settings.ollama_url + "/api/generate", data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST",
        )
        started = time.monotonic()
        last_progress = started
        response_parts: list[str] = []
        chunks = 0
        result: dict[str, Any] = {}
        logger.info(
            "local model request started",
            extra={"job_id": job_id, "stage": "script", "event": "llm_request_started", "model": self.settings.ollama_model, "purpose": purpose, "max_tokens": num_predict},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                for line in response:
                    if not line.strip():
                        continue
                    chunk = json.loads(line.decode("utf-8"))
                    if chunk.get("error"):
                        raise RuntimeError(str(chunk["error"]))
                    text = chunk.get("response")
                    if isinstance(text, str):
                        response_parts.append(text)
                        chunks += 1
                    now = time.monotonic()
                    if now - last_progress >= 15:
                        logger.info(
                            "local model is generating",
                            extra={"job_id": job_id, "stage": "script", "event": "llm_generation_progress", "model": self.settings.ollama_model, "purpose": purpose, "elapsed_seconds": round(now - started, 1), "response_chars": sum(map(len, response_parts)), "chunk_count": chunks},
                        )
                        last_progress = now
                    if chunk.get("done"):
                        result = chunk
        except (OSError, urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError, RuntimeError) as exc:
            logger.exception(
                "local model request failed",
                extra={"job_id": job_id, "stage": "script", "event": "llm_request_failed", "model": self.settings.ollama_model, "purpose": purpose, "elapsed_seconds": round(time.monotonic() - started, 1)},
            )
            raise RuntimeError(f"Ollama generation failed at {self.settings.ollama_url}") from exc
        response_text = "".join(response_parts)
        if not isinstance(response_text, str) or not response_text.strip():
            logger.error(
                "local model returned an empty response",
                extra={"job_id": job_id, "stage": "script", "event": "llm_empty_response", "model": self.settings.ollama_model, "purpose": purpose, "elapsed_seconds": round(time.monotonic() - started, 1)},
            )
            raise RuntimeError("Ollama returned an empty response")
        elapsed = time.monotonic() - started
        total_ns = result.get("total_duration")
        duration = round(float(total_ns) / 1_000_000_000, 1) if isinstance(total_ns, (int, float)) else round(elapsed, 1)
        logger.info(
            "local model request completed",
            extra={
                "job_id": job_id, "stage": "script", "event": "llm_request_completed", "model": self.settings.ollama_model,
                "purpose": purpose, "duration_seconds": duration, "elapsed_seconds": round(elapsed, 1),
                "response_chars": len(response_text), "output_tokens": result.get("eval_count"), "prompt_tokens": result.get("prompt_eval_count"),
            },
        )
        try:
            return parse_json_response(response_text)
        except (ValueError, json.JSONDecodeError):
            logger.exception(
                "local model response was not valid JSON",
                extra={"job_id": job_id, "stage": "script", "event": "llm_invalid_json", "model": self.settings.ollama_model, "purpose": purpose, "response_chars": len(response_text)},
            )
            raise
