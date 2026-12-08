# Troubleshooting and recovery

## Doctor says Ollama is unavailable

- Start the Ollama app/service and check `http://127.0.0.1:11434/api/tags` locally.
- Run `ollama pull llama3.2:3b` only after checking free disk space. Model downloads are never automatic.
- If the command itself crashes while initializing Metal, update/repair the local Ollama installation after checking its official release notes. MysteryMind checks the HTTP API only and will not run the unstable command.
- Change `OLLAMA_MODEL` only to a model already listed by `/api/tags`.

## Piper does not run

Check all four `PIPER_*` values with `./scripts/health_check.sh`. Confirm that the engine is installed in the project venv, the `.onnx` and `.onnx.json` match, the separately saved `MODEL_CARD` is readable, and the voice-use attestation is set only after license review. See [PIPER.md](PIPER.md).

## FFmpeg or captions fail

`ffmpeg -filters` must show `overlay`, `scale`, `fps`, `zoompan`, `xfade`, `loudnorm`, and `blackdetect`; the renderer does not require FFmpeg's optional `drawtext` or `subtitles` filters. Swift with AppKit and the bundled native renderer create topic-specific scene graphics and timed caption overlays on macOS. FFmpeg adds a slow camera move to each scene and dissolves between scenes. The doctor checks both Swift and the bundled helper. If either is missing, install/update Xcode Command Line Tools locally. If a particular FFmpeg build is missing a required filter, install/update FFmpeg locally after checking available disk space. No background music is added by default.

If chapters use only original graphics, set `STOCK_PROVIDER=pexels` and add a Pexels API key as `PEXELS_API_KEY` in `.env` to enable matching stock video. Then run `.venv/bin/python -m mysterymind visual-refresh JOB_ID`; it reuses the saved script, narration, and captions, validates the replacement, backs up the prior MP4, and does not upload.

For Unsplash, set `STOCK_PROVIDER=unsplash` and `UNSPLASH_ACCESS_KEY` in `.env`, then run the same `visual-refresh` command. It asks you to pick a photo per scene, tracks selected-photo downloads, credits the photographer and Unsplash in the video description, and uses the returned Unsplash image URL. Unsplash access and secret keys belong in private local configuration only; photo search uses the Access Key, not the Secret Key.

## No episode created

Open the dashboard's live job monitor, select the job ID, and inspect its detailed events. The monitor refreshes every three seconds and shows active model streaming and FFmpeg progress where available. Also check `output/.../quality.json` if present. Common safe stops include: insufficient research sources, Ollama unavailable, unsupported model output, source-audit failure, word count outside 750–1,000, Piper license attestation missing, narration duration outside 300–420 seconds, missing render filters or Swift, or no free space.

Research sources are fetched from official APIs; optional RSS URLs must be HTTPS and use an accepted institutional domain. Add suitable feeds through `RESEARCH_RSS_FEEDS` and restart the dashboard.

## Upload failed or was interrupted

- The job row stores its stage, session, progress, and video ID. Retry by job ID; do not delete or edit its row.
- A resumable session with an ambiguous final response is not restarted automatically. Check YouTube Studio first.
- If video upload completed but thumbnail upload failed, a retry reuses the stored video ID and attempts the thumbnail stage rather than inserting another video.
- OAuth invalidation: run `mysterymind authorize` again in the browser. Do not copy the token into the workflow or chat.
- A 403 may mean the authenticated channel cannot use custom thumbnails, the wrong Google account/channel was selected, or the API project/account lacks permission.
- If the quota guard stops an upload, check the Cloud Console. The local counter is conservative and not a live quota query.

## n8n does not trigger

Check both `http://127.0.0.1:5678/healthz` and `http://127.0.0.1:8000/health`. Confirm the workflow is active, uses Asia/Kolkata, and its header matches `SCHEDULER_TRIGGER_TOKEN`. The app refuses public binds by default and the trigger endpoint has no unauthenticated mode.
