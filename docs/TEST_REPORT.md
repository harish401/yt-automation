# MysteryMind AI test report

Run on **2026-12-02** on macOS 15.7.4, Apple Silicon (`arm64`), Python 3.14.3, FFmpeg/ffprobe 8.1.2.

## Automated checks

- `python3 -m unittest discover -s tests -v` — **14 tests passed**. Includes job-filtered dashboard log coverage, streamed Ollama JSON with Qwen thinking disabled, topic and publishing unit tests, project-venv Piper executable resolution, a mocked end-to-end dry run that verifies it never calls the YouTube uploader, and a real FFmpeg smoke test that checks a 1280×720 JPEG thumbnail and renders a short 1920×1080 H.264/AAC video with timed caption overlays and progress reporting.
- `python3 -m compileall -q mysterymind tests` — passed.
- `bash -n scripts/*.sh` — passed.
- `python3 -m json.tool n8n/mysterymind-daily.json` — passed.
- Dashboard log API and HTML monitor smoke test — passed; logs can be filtered by job ID.
- The last user-run `./scripts/health_check.sh` reported that Piper voice-license attestation was still missing. The user subsequently reviewed the exact model card, enabled the attestation, and completed the local job through narration, rendering, and quality checks. n8n and Pexels are optional and unset; scheduled publishing remains disabled.

## Remaining local setup

No required local blocker remains for dry-run generation. Google OAuth client/token and local dashboard/scheduler tokens are present. n8n and Pexels are optional and unset; scheduled publishing remains disabled.

The user generated job `55d750a1-6b17-41f0-91e9-267c3247a8b0` as a local dry-run. It contains an 820-word script and an H.264/AAC video of 359.97 seconds; all automated quality checks passed, including the 1280×720 JPEG thumbnail check. No YouTube upload was attempted. Automated source review is not human fact-checking, so factual review remains necessary before any upload.
