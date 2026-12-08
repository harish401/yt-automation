# Tamil local-video module

The opt-in `tamil-video` command keeps the pipeline local and checkpointed:

```bash
./.venv/bin/mysterymind tamil-video --job-id tamil-demo --max-runtime-minutes 110
./.venv/bin/mysterymind tamil-video --job-id tamil-demo --resume
```

Stages are written to `output/tamil/<job-id>/checkpoint.json`:

1. Ollama creates a Tamil JSON script with English concrete visual prompts.
2. Piper synthesizes each scene and writes `captions.srt`.
3. ComfyUI (if `COMFYUI_URL` and `COMFYUI_WORKFLOW` are configured) or an LTX wrapper (if `LTX_COMMAND` is configured) creates visuals. Production mode refuses to use the vector renderer.
4. FFmpeg muxes visuals and narration into `episode.mp4`.
5. The checkpoint records duration and allows a later resume without repeating completed stages.

The current `tamil-video` command is a rendering worker, not a source-audited YouTube publisher. Do not attach a timer that calls it and assume it schedules: it will only create local artifacts. Tamil automatic publishing needs a separate source/claims packet and the Tamil channel profile (`GOOGLE_CLIENT_SECRETS_FILE`, `GOOGLE_TOKEN_FILE`, and `YOUTUBE_CHANNEL_ID`) before it can be enabled safely.

If no visual backend is configured, the job fails with an actionable configuration error; it does not silently create vector slides. Set `TAMIL_ALLOW_VECTOR_FALLBACK=true` only for a deliberate local smoke test. `TAMIL_ALLOW_DEMO_SCRIPT=true` enables a clearly labelled demo script only when Ollama is unavailable.

The official LTX API adapter is an explicit paid opt-in. Set `LTXV_API_KEY` (or the legacy local `LTX_KEY`), `LTX_API_MODEL`, and run with `TAMIL_VISUAL_BACKEND=ltx_api`. The adapter submits one asynchronous text-to-video job per scene, polls it, downloads each MP4, and then muxes the Piper narration. Merely storing an API key never triggers a request.

For a no-LTX-cost run, use `TAMIL_VISUAL_BACKEND=hybrid`. This downloads topic-matched Pexels/Pixabay video (using the configured free API keys), adds FFmpeg camera motion, scene transitions, editorial titles, captions, and the local Tamil narration. Every scene must have a downloaded MP4; hybrid mode refuses vector fallback when a stock search misses.

The repository does not download ComfyUI, LTX, voice models, or checkpoints automatically. A Tamil Piper voice model (`ta` metadata) and its exact model card/license attestation can be supplied; English Piper models are rejected. On macOS, `TAMIL_TTS_BACKEND=auto` uses the installed `Vani (ta_IN)` system voice when no Tamil Piper model is present.

## InstaBox deployment policy

The worker is designed to stop cleanly at a runtime budget and resume from a checkpoint. It intentionally does not send periodic fake requests or run a busy loop to defeat free-tier idle suspension or runtime limits. Deploy the service as a normal worker, persist `output/tamil` on durable storage, and trigger the next `--resume` run through the provider's supported scheduler or an operator after the machine is available.
