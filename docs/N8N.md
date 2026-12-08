# Local n8n scheduler

The included workflow is `n8n/mysterymind-daily.json`. It is inactive and contains a daily 08:00 Asia/Kolkata Schedule Trigger followed by one authenticated HTTP Request to the local FastAPI worker. The worker checks Google Trends RSS for the countries in `TREND_REGIONS` (default: India, US, UK, Canada, Australia, Germany, France, Brazil, and Japan), chooses a suitable story-led trend, then researches and creates the episode. If no suitable trend is available, it uses the existing topic bank. There is no Execute Command node, so the workflow also works when Execute Command is disabled.

## Start services on the Mac

In two terminals:

```bash
./scripts/start_dashboard.sh
./scripts/start_n8n.sh
```

The n8n script uses the npm-supported self-hosted install path and pins the current stable line to `2.49.8` by default (`N8N_VERSION` can be overridden deliberately). It stores the n8n user folder under `data/n8n`, sets `Asia/Kolkata`, and binds to `127.0.0.1:5678`. Docker was not present on the inspected Mac, so this setup uses npm instead.

On first start, open `http://127.0.0.1:5678` and finish n8n's owner/user-management setup. Keep the n8n owner account protected with a strong password and do not expose this port through a router, public tunnel, or unauthenticated reverse proxy. `N8N_SECURE_COOKIE=false` is used only because the local-only editor uses HTTP; never expose this instance over a network with that setting.

## Import and activate

1. In n8n, import `n8n/mysterymind-daily.json`.
2. Open **Trigger local worker over authenticated HTTP** and replace `REPLACE_WITH_SCHEDULER_TRIGGER_TOKEN` in the `X-Scheduler-Token` header with the value of `SCHEDULER_TRIGGER_TOKEN` from the local `.env` file. Do not put Google/Pexels credentials in n8n.
3. Confirm the workflow timezone is `Asia/Kolkata`, save it, and run a manual test while the dashboard is running. `/api/scheduler/trigger` returns immediately; the job runs in the background.
4. Activate the workflow only after the app setup and OAuth steps are complete. The workflow's activation is separate from the app's automatic-publishing switch.

The local worker rejects scheduler requests until the token is configured. The workflow's token placeholder is safe to commit; the real token should be entered only in local n8n storage.

## If a run is missed

n8n does not backfill while the Mac is asleep or shut down. Keep the Mac awake, network-connected, and both terminals running at the scheduled time. Use the dashboard's **Start dry run** for a local run, or `mysterymind daily` for the scheduler path. Failed jobs can be retried from the dashboard; retries do not turn on publishing.
