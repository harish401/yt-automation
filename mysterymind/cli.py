from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .config import Settings
from .db import Database
from .doctor import doctor_payload
from .logging_config import configure_logging
from .pipeline import Pipeline
from .publishing import publish_configuration
from .youtube_upload import authorize_desktop, authorized_channel_info, create_upload_client


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mysterymind", description="Local-first educational documentary automation")
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor", help="Check local requirements without printing secrets")
    doctor.add_argument("--json", action="store_true", help="Print machine-readable output")
    run = sub.add_parser("run", help="Generate today's episode locally; defaults to dry-run and never uploads")
    mode = run.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Generate and quality-check locally (default)")
    mode.add_argument("--schedule", action="store_true", help="Request private upload and scheduled publishing if all gates are enabled")
    daily = sub.add_parser("daily", help="Run the scheduled daily pipeline; publishing still requires explicit gates")
    daily.add_argument("--dry-run", action="store_true", help="Generate locally without uploading")
    retry = sub.add_parser("retry", help="Resume a failed job without uploading")
    retry.add_argument("job_id")
    retry.add_argument("--dry-run", action="store_true")
    visuals = sub.add_parser("visual-refresh", help="Re-render a completed local job with motion and optional Pexels footage; never uploads")
    visuals.add_argument("job_id")
    tamil = sub.add_parser("tamil-video", help="Generate a checkpointed Tamil video with local Ollama/Piper and optional ComfyUI/LTX")
    tamil.add_argument("--job-id", default=None, help="Stable job id used for resume (default: tamil-<timestamp>)")
    tamil.add_argument("--resume", action="store_true", help="Resume completed stages from checkpoint.json")
    tamil.add_argument("--max-runtime-minutes", type=int, default=None, help="Stop cleanly before this runtime budget")
    tamil.add_argument("--topic", default=None, help="Explicit topic for the Tamil story script")
    sub.add_parser("authorize", help="Open the Google Desktop OAuth flow in a browser")
    sub.add_parser("channel-info", help="Show the channel resolved by the configured OAuth profile; never uploads")
    upload = sub.add_parser("upload", aliases=["private-upload"], help="Upload one quality-passed video with explicit privacy selection")
    upload.add_argument("--job-id", required=True)
    upload.add_argument("--privacy-status", choices=["private", "unlisted", "public"], default="private")
    upload.add_argument("--confirm", action="store_true", help="Proceed to the Terms notice and interactive upload certification")
    serve = sub.add_parser("serve", help="Start the localhost dashboard")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    return parser


def _private_upload(settings: Settings, db: Database, job_id: str, privacy_status: str, confirmation_requested: bool) -> dict:
    if not confirmation_requested:
        raise RuntimeError("Upload requires --confirm. The next step shows the Terms notice and asks for an interactive certification.")
    if not settings.youtube_upload_enabled:
        raise RuntimeError("Set YOUTUBE_UPLOAD_ENABLED=true in .env before private upload")
    job = db.get_job(job_id)
    if not job:
        raise RuntimeError("Job not found")
    if job["status"] not in {"ready", "completed_dry_run", "publish_blocked", "failed", "private_uploaded"}:
        raise RuntimeError(f"Job status {job['status']} is not ready for a private test upload")
    if not job.get("output_path"):
        raise RuntimeError("Job has no final video output")
    work_dir = Path(job["output_path"]).parent
    try:
        qa = json.loads((work_dir / "quality.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Quality report is missing or unreadable") from exc
    if not qa.get("passed"):
        raise RuntimeError("Quality report did not pass; no upload attempted")
    print("By continuing, certify that this upload complies with the YouTube Terms of Service and Community Guidelines, and respects others’ copyright and privacy rights: https://www.youtube.com/t/terms")
    print(f"Selected privacy status: {privacy_status}. A scheduled daily release always starts private.")
    if input("Type exactly I CERTIFY THIS UPLOAD to continue: ").strip() != "I CERTIFY THIS UPLOAD":
        raise RuntimeError("Upload certification did not match; no upload attempted")
    from .pipeline import _load_episode
    episode = _load_episode(work_dir / "episode.json")
    uploader = create_upload_client(settings, db)
    db.update_job(job_id, status="running", stage="private_test_upload", upload_state="private_test_uploading")
    video_id = uploader.upload(job_id, Path(job["output_path"]), work_dir / "thumbnail.jpg", episode, schedule=False, privacy_status=privacy_status)
    state = {"private": "private_uploaded", "unlisted": "unlisted_uploaded", "public": "public_uploaded"}[privacy_status]
    db.update_job(job_id, status=state, stage="complete", video_id=video_id, upload_state=state)
    return {"job_id": job_id, "video_id": video_id, "privacy": privacy_status}


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = Settings.load()
    settings.ensure_dirs()
    configure_logging(settings.log_dir)
    db = Database(settings.db_path)
    try:
        if args.command == "doctor":
            report = doctor_payload(settings, db)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                for check in report["checks"]:
                    state = "OK" if check["ok"] else ("OPTIONAL" if not check["required"] else "MISSING")
                    print(f"[{state}] {check['name']}: {check['detail']}")
                print("Required checks: " + ("passed" if report["ok"] else "not ready"))
            return 0 if report["ok"] else 1
        if args.command == "authorize":
            authorize_desktop(settings)
            return 0
        if args.command == "channel-info":
            print(json.dumps(authorized_channel_info(settings), ensure_ascii=False, indent=2))
            return 0
        if args.command in {"upload", "private-upload"}:
            print(json.dumps(_private_upload(settings, db, args.job_id, args.privacy_status, args.confirm), indent=2))
            return 0
        if args.command == "serve":
            import uvicorn
            host = args.host or settings.host
            if host not in {"127.0.0.1", "localhost", "::1"}:
                raise RuntimeError("Dashboard must bind to localhost. Set APP_HOST=127.0.0.1; do not expose it publicly.")
            from .dashboard import create_app
            uvicorn.run(create_app(settings, db), host=host, port=args.port or settings.port, log_level="info")
            return 0
        if args.command == "visual-refresh":
            from .visual_refresh import refresh_job_visuals
            print(json.dumps(refresh_job_visuals(settings, db, args.job_id), indent=2))
            return 0
        if args.command == "tamil-video":
            from .tamil_video import TamilVideoConfig, TamilVideoJob
            job_id = args.job_id or time.strftime("tamil-%Y%m%d-%H%M%S")
            config = TamilVideoConfig.from_settings(settings)
            overrides = dict(config.__dict__)
            if args.max_runtime_minutes is not None:
                overrides["max_runtime_minutes"] = max(5, args.max_runtime_minutes)
            if args.topic:
                overrides["topic"] = args.topic
            config = TamilVideoConfig(**overrides)
            result = TamilVideoJob(settings, job_id, config=config).run(resume=args.resume)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("status") in {"complete", "paused_for_budget"} else 1
        pipeline = Pipeline(settings, db)
        if args.command == "run":
            dry_run = not args.schedule
            result = pipeline.run_daily(dry_run=dry_run, auto_publish=args.schedule)
        elif args.command == "daily":
            result = pipeline.run_daily(dry_run=args.dry_run, auto_publish=not args.dry_run, day_key_suffix="auto")
        elif args.command == "retry":
            result = pipeline.run_job(args.job_id, dry_run=args.dry_run, auto_publish=False)
        else:
            raise RuntimeError("Unknown command")
        print(json.dumps({"job_id": result.get("id"), "status": result.get("status"), "stage": result.get("stage"), "video": result.get("output_path"), "error": result.get("error")}, indent=2))
        return 0 if result.get("status") not in {"failed", "publish_blocked"} else 1
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"MysteryMind: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
