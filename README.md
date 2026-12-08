# MysteryMind AI

Local-first Python automation for producing source-aware, 5–7 minute educational documentaries and optionally scheduling them on YouTube. The project does not contact YouTube until you authorize OAuth and explicitly enable upload. Public, unlisted, and private manual uploads are separate per-video choices after every quality gate passes. Daily scheduled uploads start private and use YouTube `status.publishAt`.

## What is implemented

- Python 3.11+ CLI, local FastAPI dashboard, and SQLite job/topic/source/quota state.
- Rotating seven-category topic bank with duplicate prevention and local-model replenishment after the bank is exhausted.
- Daily Google Trends RSS discovery across India, the US, UK, Canada, Australia, Germany, France, Brazil, and Japan; a story-led, suitable trend is selected before research, with the topic bank as a fallback. Configure the sampled countries with `TREND_REGIONS`.
- Trend signals decide what to research; the linked news and independent research sources still have to pass the existing evidence and quality checks before any upload can be scheduled. If a trend's retrieved metadata cannot support a safe script, the worker records that trend as failed and automatically renders one source-backed topic-bank fallback instead of requiring a manual code edit.
- Research adapters for OpenAlex, Crossref, NASA Image and Video Library metadata, optional Smithsonian Open Access, Wikipedia background context, and operator-configured trusted institutional RSS feeds (NASA, ESA, NOAA, universities, Smithsonian, and `.gov`/`.edu` hosts).
- Ollama JSON generation with source IDs, a second local evidence audit for each main claim, and strict 750–1,000 narration-word validation. Wikipedia alone cannot pass the source gate.
- Piper scene narration, approximate phrase-timed SRT captions, optional Pexels footage with source/photographer/license records, topic-specific original AppKit graphics, slow camera motion, dissolves, timed caption overlays, 1080p FFmpeg render, and generated thumbnail. This renderer does not require FFmpeg's optional text filters.
- FFprobe/media QA for codec, resolution, frame rate, duration, audio, captions, thumbnail, source coverage, audit status, metadata, duplicate topic, sustained black intervals, and the local upload quota guard.
- Google Desktop OAuth with the `youtube.upload` scope, token file permissions, persisted resumable upload URL/offset, private-first scheduled uploads, thumbnail upload, and duplicate-safe recovery.
- Local dashboard and inactive n8n workflow. The n8n workflow uses an authenticated HTTP Request node; it does not use Execute Command.
- Failure alerts through optional webhook or SMTP settings, JSON logs, retries, and resumable failed-job recovery.

## Mac environment observed for this build

- Apple Silicon (`arm64`), macOS 15.7.4, Python 3.14.3, and 16 GB RAM, as reported by the latest local health check.
- FFmpeg, ffprobe, Homebrew, and the Ollama app are available. Ollama is responding over HTTP, with `qwen3:8b` installed and configured in `.env`.
- Google OAuth client and token files are present. Piper and n8n are not installed/running; automatic publishing remains disabled.
- Approximately 10.2 GB free disk space at the latest local health check. Piper voice files are still needed. The implementation did not install packages or download model/voice assets.

The local services and credentials are partly configured. A real narrated episode still needs a Piper voice model, matching model card, and explicit license review. Available disk space leaves limited headroom for retained videos.

## Setup

`scripts/install_macos.sh` creates a project-local `.venv`, installs only Python runtime dependencies into that venv, creates private local data/output/secrets folders, and creates a local `.env` with random dashboard/scheduler tokens. It does not install Homebrew packages, Ollama, FFmpeg, Piper, n8n, Docker, or a model.

```bash
cd /Users/harishs/Downloads/youtube-automation
./scripts/install_macos.sh
./scripts/health_check.sh
```

If a required system tool is missing, install it locally yourself. Swift with AppKit (normally available with Xcode Command Line Tools) is required for the original graphics and captions. Typical Homebrew commands are `brew install ffmpeg ollama`; the install script intentionally does not run them. Keep at least 3 GB free before starting a generation run; a 16 GB Mac is recommended for the configured 3B local model.

### Ollama

1. Start the Ollama app/service and confirm `http://127.0.0.1:11434/api/tags` responds.
2. The current setup uses the already installed `qwen3:8b` model. If changing models, update `OLLAMA_MODEL` in `.env` to the exact name shown by `/api/tags`.
3. Run `./scripts/health_check.sh`. Pipeline generation checks `/api/tags` before researching a job and refuses to continue if the configured model is unavailable. It never downloads a model automatically.

### Piper

Follow [docs/PIPER.md](docs/PIPER.md). The code refuses narration until the voice model, matching `MODEL_CARD`, and explicit license attestation are present. Voice models are not bundled.

### Run a dry run

```bash
.venv/bin/python -m mysterymind doctor
.venv/bin/python -m mysterymind run --dry-run
```

A full dry run uses local research, Ollama, Piper, FFmpeg, and QA, but never uploads. The user reviewed the selected Piper model card and completed a six-minute local dry-run with all quality checks passing. Mocked end-to-end tests also verify that a dry run never calls the YouTube uploader.

### Video visuals

By default, each scene uses a media fallback chain: relevant Pixabay moving video first, Pexels moving video for remaining gaps when configured, Unsplash still photos for remaining gaps, then original topic-specific AppKit motion graphics. Set `PIXABAY_API_KEY`, `PEXELS_API_KEY`, and `UNSPLASH_ACCESS_KEY` in `.env`; Pixabay search responses are cached for 24 hours, and source credits are appended to the episode description. Unsplash provides photos, not video; its download events are tracked and photographer credits are included. Set `STOCK_PROVIDER=pixabay` or `STOCK_PROVIDER=unsplash` to use one provider explicitly, or `STOCK_PROVIDER=pexels` with `PEXELS_API_KEY` for Pexels footage. Scenes without an appropriate asset always keep an original animated illustration instead of an empty or generic blue screen. `visual-refresh` also offers a human-selected Unsplash picker for an existing episode. Refreshing an already-generated local episode does not repeat research or narration; it quality-checks the new MP4, keeps a timestamped backup, and never uploads. Never put API keys in source code or send them through chat.

#### Optional stickman videos and Shorts

`dynamic_documentary` is an additional opt-in renderer. It asks Ollama for structured scene semantics, resolves composable vector objects, animates them with a scene graph, and writes scene plans, asset resolutions, and QA under `dynamic-documentary/`. It does not change the current production default.

`VIDEO_RENDER_STYLE` selects the visual output for newly generated jobs. `legacy` is the default and keeps the existing 16:9 renderer. `coded_editorial` disables Pixabay, Pexels, Unsplash, and manual media and renders the existing Swift motion-graphics timeline. `animated_2d` is the SVG-first documentary engine: it disables stock media, builds individual SVG objects from narration beats, animates paths/scale/camera movement, rasterizes with CairoSVG, and muxes with FFmpeg at 1920x1080 with synchronized captions. `animated_2d` also creates the existing 30–60 second 9:16 recap at `episode-shorts.mp4`. `editorial` keeps 16:9 and adds a charcoal/red documentary treatment over sourced footage; `stickman` keeps the normal 16:9 episode and adds a locally drawn guide whose entrance and gesture are selected from each scene's narration. `stickman_with_shorts` does the same and also creates a 30–60 second 9:16 recap at `episode-shorts.mp4`; it uses a complete source-audited passage, local Piper narration, timed story beats, and burned-in captions. `editorial_with_shorts` applies the editorial style to full episodes while preserving the animated-stickman Short. The Short uses YouTube's automatically selected preview frame and does not set a custom thumbnail. Map visuals use route diagrams by default; an Earth globe is drawn only when a scene explicitly describes Earth or a globe. Change this value in `.env` and restart the app/worker to apply it. Existing completed videos are not re-rendered.

The dashboard shows a separate Short job and link when one is available. Set `VIDEO_RENDER_STYLE=legacy` to return new jobs to the old format. These modes use the existing local Swift/AppKit and FFmpeg tools and do not call image-generation services.

### Dashboard

```bash
./scripts/start_dashboard.sh
```

Open `http://127.0.0.1:8000`. The dashboard shows the current topic, job stages, checks, output artifacts, retries, and publish settings. Its live job monitor filters detailed logs by job and refreshes every three seconds; it reports research adapters, streamed Ollama generation, each Piper scene, FFmpeg render progress, and quality results. Prompts and narration text are omitted from logs. It binds to loopback only. Its mutation actions require the random `DASHBOARD_TOKEN` stored in the local `.env`; the browser prompts for it and does not save it.

### YouTube authorization and publishing

See [docs/YOUTUBE_OAUTH.md](docs/YOUTUBE_OAUTH.md). First run a dry run, then authorize the Desktop OAuth client. A one-video upload is only available after the QA report passes and requires an interactive certification. Scheduled daily publishing additionally requires `YOUTUBE_UPLOAD_ENABLED=true`, the correct authorized channel selected/confirmed in the dashboard, and the explicit schedule switch. Keep all upload switches off during initial setup.

Scheduled upload state is always `private` with a future `publishAt`. It is never posted publicly before QA passes. A separate per-video action can explicitly upload as private, unlisted, or public after QA and a certification prompt. The app does not claim monetization or revenue.

### n8n scheduler

See [docs/N8N.md](docs/N8N.md). Start the local app and n8n in separate terminals, import `n8n/mysterymind-daily.json`, replace the placeholder token in the HTTP Request node with `SCHEDULER_TRIGGER_TOKEN`, check its timezone, then activate it. Each daily run checks Google Trends in the configured countries and selects a suitable current story before research; if the feed or model is unavailable, it falls back to the topic bank. The workflow is disabled by default. Keep both processes running and the Mac awake for the 08:00 Asia/Kolkata run. No public endpoint, reverse proxy, tunnel, or unauthenticated n8n instance is required.

If Execute Command is unavailable or disabled, no change is needed: the provided workflow already triggers the local worker through authenticated HTTP.

## Commands

```text
mysterymind doctor [--json]          Check tools, model, voice/license card, OAuth paths, disk, and n8n
mysterymind run [--dry-run]          Generate today locally; dry-run is the default
mysterymind run --schedule           Request the gated private + scheduled upload path
mysterymind daily                    n8n/CLI daily path; still subject to local switches
mysterymind retry JOB_ID             Resume a failed job without uploading
mysterymind visual-refresh JOB_ID    Re-render saved narration with motion and optional stock footage
mysterymind authorize                Open the Google Desktop OAuth flow
mysterymind upload --job-id ID       One explicitly certified video upload; choose privacy status
mysterymind serve                    Start the localhost dashboard
```

One-command health check: `./scripts/health_check.sh`. The tested results and environment blockers are recorded in [docs/TEST_REPORT.md](docs/TEST_REPORT.md).

## Research and factual limits

The research module calls explicit APIs and configured feeds; it does not crawl arbitrary websites. It saves original source URLs, publisher metadata, summaries/abstracts, retrieval timestamps, and asset attribution. At least two independent non-encyclopedia sources and at least one scholarly source are required. The local model also audits each claim against the returned source metadata; unsupported claims stop the job.

The evidence audit is a second model pass over abstracts/snippets, not a guarantee that every claim is true or that a source's full methods were reviewed. The local model can make mistakes. Sensitive, fast-moving, disputed, or high-stakes claims need a stronger source review before upload. The scheduler fails closed when source coverage or model audit checks fail. Configure official RSS feeds in `RESEARCH_RSS_FEEDS` using links from the source organizations' own feed catalogs; only HTTPS `.gov`, `.edu`, NASA, ESA, NOAA, and Smithsonian domains are accepted.

## Data and recovery

- SQLite: `data/mysterymind.sqlite3`; secrets and database files are ignored by Git and created with restrictive permissions.
- Output: `output/YYYY-MM/YYYY-MM-DD_JOBID/` contains script, episode JSON, citations, assets, scene WAVs, final narration, SRT, thumbnail, MP4, and quality report.
- Logs: `logs/mysterymind.log` in JSON lines.
- `mysterymind retry JOB_ID` resumes a failed generation/upload. The Google resumable session URL and byte progress remain in SQLite and are excluded from dashboard JSON. If a resumable session expires or its result is ambiguous, the uploader refuses to create a replacement video automatically; check YouTube Studio before acting.
- No generated output or local data is auto-deleted. The doctor warns when free space is below the configured 3 GB floor.
- Optional alerts: `ALERT_WEBHOOK_URL`, or `ALERT_SMTP_HOST`, `ALERT_SMTP_PORT`, `ALERT_EMAIL_TO`, `ALERT_EMAIL_FROM`, `ALERT_SMTP_USER`, and `ALERT_SMTP_PASSWORD` in `.env`.

## Current implementation limitations

- The generated sample episode is local under `output/` and is not checked into the project. Its source summaries passed automated checks, but still need human factual review before any upload.
- Source-level factual QA uses abstracts/snippets and a second local-model audit; it does not constitute independent human fact-checking.
- n8n still needs local setup. Google OAuth is authorized; tokens for an external app in Testing state may expire after seven days, so review the OAuth guide before unattended scheduling.
- YouTube quota checking uses a local count of `videos.insert` session starts, not live quota data from Google. Set `YOUTUBE_DAILY_UPLOAD_LIMIT` to the limit shown in your Cloud Console.
- The Mac must be awake, connected, and running both local services at the scheduled time. This is a local system, not a hosted always-on service.
