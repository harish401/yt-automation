from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import Settings
from .tts import piper_command


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    required: bool = True


def _http_json(url: str, timeout: float = 2) -> tuple[int, dict | None]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            raw = response.read(1024 * 1024)
            return response.status, json.loads(raw.decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return 0, None


def run_doctor(settings: Settings) -> list[Check]:
    checks: list[Check] = []
    is_mac = platform.system() == "Darwin"
    checks.append(Check("macOS", is_mac, f"{platform.system()} {platform.mac_ver()[0] or platform.release()}; architecture {platform.machine()}"))
    py_supported = sys.version_info >= (3, 11)
    checks.append(Check("Python", py_supported, f"{sys.version.split()[0]} at {sys.executable}; requires 3.11+"))

    for binary in ("ffmpeg", "ffprobe"):
        executable = shutil.which(binary)
        version = "not found"
        if executable:
            try:
                proc = subprocess.run([executable, "-version"], capture_output=True, text=True, timeout=5, check=False)
                version = (proc.stdout.splitlines() or [proc.stderr.splitlines()[0] if proc.stderr else "installed"])[0]
            except (OSError, subprocess.TimeoutExpired):
                version = "found but version check failed"
        checks.append(Check(binary, bool(executable), version))

    ffmpeg = shutil.which("ffmpeg")
    filters_ok = False
    filter_detail = "ffmpeg unavailable"
    if ffmpeg:
        try:
            proc = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=5, check=False)
            filter_text = proc.stdout + proc.stderr
            available = {
                match.group(1) for line in filter_text.splitlines()
                if (match := re.match(r"\s*[.A-Z]{2,3}\s+([a-z0-9_]+)\s", line))
            }
            required_filters = {"overlay", "scale", "fps", "zoompan", "xfade", "loudnorm", "blackdetect"}
            missing = sorted(required_filters - available)
            filters_ok = not missing
            filter_detail = "required render and QA filters available" if filters_ok else f"missing FFmpeg filters: {', '.join(missing)}"
        except (OSError, subprocess.TimeoutExpired):
            filter_detail = "could not inspect FFmpeg filters"
    checks.append(Check("FFmpeg filters", filters_ok, filter_detail))

    swift = shutil.which("swift")
    native_script = Path(__file__).with_name("render_cards.swift")
    checks.append(Check("Native graphics renderer", bool(swift and native_script.is_file()), f"Swift {'found' if swift else 'not found'}; AppKit card renderer {'present' if native_script.is_file() else 'missing'}"))
    stickman_required = settings.video_render_style not in {"legacy", "animated_2d", "dynamic_documentary"}
    stickman_files = [Path(__file__).with_name("render_stickman_overlay.swift")]
    if settings.video_render_style in {"stickman_with_shorts", "editorial_with_shorts"}:
        stickman_files.append(Path(__file__).with_name("render_stickman_short.swift"))
    stickman_ready = bool(swift) and all(path.is_file() for path in stickman_files)
    checks.append(Check(
        "Stickman renderer",
        stickman_ready if stickman_required else True,
        f"VIDEO_RENDER_STYLE={settings.video_render_style}; " + ("Swift/AppKit renderers available" if stickman_ready else "requires Swift and its bundled renderer scripts") if stickman_required else "disabled; the legacy renderer is active",
        required=stickman_required,
    ))

    status, payload = _http_json(settings.ollama_url + "/api/tags")
    models = payload.get("models", []) if payload else []
    names = {item.get("name") for item in models if isinstance(item, dict)}
    checks.append(Check("Ollama HTTP server", status == 200, f"{settings.ollama_url}: {'reachable' if status == 200 else 'not reachable'}; CLI is not invoked"))
    model_ok = settings.ollama_model in names or any(name and name.split(":")[0] == settings.ollama_model.split(":")[0] for name in names)
    checks.append(Check("Ollama model", model_ok, f"configured model {settings.ollama_model}; installed models: {', '.join(sorted(names)) or 'none'}"))

    piper_parts = piper_command(settings)
    piper_path = piper_parts[0] if piper_parts and Path(piper_parts[0]).is_file() else (shutil.which(piper_parts[0]) if piper_parts else None)
    piper_ok = bool(piper_path)
    piper_detail = f"{piper_path or 'not found'}; model {'found' if settings.piper_model_path.is_file() else 'missing'} at {settings.piper_model_path}"
    checks.append(Check("Piper", piper_ok, piper_detail))
    checks.append(Check("Piper voice model", settings.piper_model_path.is_file(), piper_detail))
    checks.append(Check("Piper voice license card", settings.piper_model_card_path.is_file(), f"{'present' if settings.piper_model_card_path.is_file() else 'missing'} at {settings.piper_model_card_path}; review the exact model card before use"))
    checks.append(Check("Piper voice license attestation", settings.piper_voice_license_approved, "approved for intended use" if settings.piper_voice_license_approved else "not approved; review the voice dataset/model license before generating narration"))

    checks.append(Check("Google OAuth client file", settings.google_client_secrets_file.is_file(), f"{'present' if settings.google_client_secrets_file.is_file() else 'not configured'} at {settings.google_client_secrets_file}", required=False))
    checks.append(Check("Google OAuth token", settings.google_token_file.is_file(), f"{'present' if settings.google_token_file.is_file() else 'not authorized'}; contents are not read by doctor", required=False))
    checks.append(Check("Pexels API key", bool(settings.pexels_api_key), "configured" if settings.pexels_api_key else "not configured; Pixabay or original title-card fallback is enabled", required=False))
    checks.append(Check("Pixabay API key", bool(settings.pixabay_api_key), "configured" if settings.pixabay_api_key else "not configured; Unsplash or original graphics will fill visual gaps", required=False))
    checks.append(Check("Unsplash Access Key", bool(settings.unsplash_access_key), "configured" if settings.unsplash_access_key else "not configured; Pixabay or original graphics will fill visual gaps", required=False))

    free_gb = shutil.disk_usage(settings.root).free / (1024**3)
    checks.append(Check("Free disk", free_gb >= settings.min_free_disk_gb, f"{free_gb:.1f} GB free; minimum configured {settings.min_free_disk_gb:.1f} GB"))

    n8n_status, _ = _http_json("http://127.0.0.1:5678/healthz")
    checks.append(Check("n8n reachability", n8n_status == 200, "http://127.0.0.1:5678/healthz reachable" if n8n_status == 200 else "not reachable on localhost:5678; optional until n8n is configured", required=False))

    try:
        ZoneInfo(settings.timezone)
        hour, minute = (int(part) for part in settings.publish_time.split(":"))
        publish_time_ok = 0 <= hour <= 23 and 0 <= minute <= 59
    except (KeyError, ValueError):
        publish_time_ok = False
    checks.append(Check("Publishing timezone/time", publish_time_ok, f"{settings.publish_time} in {settings.timezone}" if publish_time_ok else "invalid timezone or publish time; use a ZoneInfo name and HH:MM", required=False))
    checks.append(Check("Scheduler trigger token", bool(settings.scheduler_trigger_token), "configured" if settings.scheduler_trigger_token else "not configured; n8n endpoint will reject requests", required=False))
    checks.append(Check("Dashboard token", bool(settings.dashboard_token), "configured" if settings.dashboard_token else "not configured; dashboard actions are disabled", required=False))
    try:
        memory_result = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3, check=False)
        memory_gb = int(memory_result.stdout.strip()) / (1024**3)
        checks.append(Check("Memory", memory_gb >= 8, f"{memory_gb:.1f} GB RAM; 16 GB is recommended for local inference"))
    except (OSError, ValueError):
        checks.append(Check("Memory", False, "unable to detect physical memory", required=False))
    return checks


def doctor_payload(settings: Settings, db=None) -> dict:
    checks = run_doctor(settings)
    if db is not None:
        from .publishing import publish_configuration
        config = publish_configuration(settings, db)
        label = "enabled and confirmed" if config["effective_enabled"] else "disabled until upload switch, dashboard confirmation, and OAuth setup are complete"
        checks.append(Check("Scheduled publishing gate", bool(config["effective_enabled"]), label, required=False))
    return {"ok": all(check.ok for check in checks if check.required), "checks": [asdict(check) for check in checks]}
