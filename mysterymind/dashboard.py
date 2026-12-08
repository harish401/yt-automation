from __future__ import annotations

import hmac
import json
import logging
import secrets
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import Settings
from .db import Database
from .doctor import doctor_payload
from .logging_config import redact
from .pipeline import Pipeline, _load_episode
from .publishing import publish_configuration
from .topics import today_key

logger = logging.getLogger("mysterymind.dashboard")


def create_app(settings: Settings | None = None, db: Database | None = None, pipeline: Pipeline | None = None):
    try:
        from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query
        from fastapi.responses import HTMLResponse
        from pydantic import BaseModel, Field
    except ImportError as exc:
        raise RuntimeError("Dashboard dependencies are missing. Run `python -m pip install -e .` in the project venv.") from exc

    settings = settings or Settings.load()
    settings.ensure_dirs()
    db = db or Database(settings.db_path)
    pipeline = pipeline or Pipeline(settings, db)
    app = FastAPI(title="MysteryMind AI", version="0.1.0", docs_url=None, redoc_url=None)

    class ConfigurationUpdate(BaseModel):
        publish_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
        short_publish_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
        auto_publish_enabled: bool
        confirmed_channel: str = Field(default="", max_length=160)
        confirmation_phrase: str = Field(default="", max_length=80)

    class UploadRequest(BaseModel):
        privacy_status: str = Field(pattern="^(private|unlisted|public)$")
        confirmation_phrase: str = Field(default="", max_length=80)

    def dashboard_auth(token: str | None) -> None:
        if not settings.dashboard_token:
            raise HTTPException(status_code=503, detail="Set DASHBOARD_TOKEN in local .env before changing settings or starting jobs")
        if not token or not hmac.compare_digest(token, settings.dashboard_token):
            raise HTTPException(status_code=401, detail="Dashboard token is missing or incorrect")

    def trigger_auth(token: str | None) -> None:
        if not settings.scheduler_trigger_token:
            raise HTTPException(status_code=503, detail="Scheduler endpoint is disabled until SCHEDULER_TRIGGER_TOKEN is set")
        if not token or not hmac.compare_digest(token, settings.scheduler_trigger_token):
            raise HTTPException(status_code=401, detail="Scheduler trigger token is missing or incorrect")

    def safe_job(job: dict | None):
        if not job:
            return None
        fields = ("id", "day_key", "topic", "category", "status", "stage", "created_at", "updated_at", "attempts", "error", "output_path", "video_id", "upload_state", "duration_seconds")
        result = {key: (redact(str(job.get(key))) if key == "error" and job.get(key) else job.get(key)) for key in fields}

        def local_publish_label(value):
            if not isinstance(value, str):
                return None
            try:
                publish_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
                return publish_at.astimezone(ZoneInfo(settings.timezone)).strftime("%b %d, %Y · %I:%M %p %Z")
            except (ValueError, TypeError):
                return None

        try:
            metadata = json.loads(job.get("result_json") or "{}")
            if not isinstance(metadata, dict):
                metadata = {}
            result["asset_kind"] = metadata.get("asset_kind", "video")
            result["output_filename"] = Path(str(job.get("output_path") or "")).name
            result["publish_at_local"] = local_publish_label(metadata.get("publish_at"))
            result["shorts_publish_at_local"] = local_publish_label(metadata.get("shorts_publish_at"))
            result["shorts_video_id"] = metadata.get("shorts_video_id")
            output_path = Path(str(job.get("output_path") or "")).resolve()
            shorts_value = metadata.get("shorts_video")
            shorts_video = Path(str(shorts_value)).resolve() if shorts_value else (output_path.parent / "episode-shorts.mp4").resolve()
            result["shorts_available"] = (
                (metadata.get("asset_kind") == "short" or metadata.get("shorts_video") == str(shorts_video))
                and shorts_video.is_relative_to(settings.output_dir.resolve())
                and shorts_video.is_file()
            )
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            result["shorts_available"] = False
        return result

    def start_daily(dry_run: bool = False, schedule: bool = False) -> None:
        try:
            result = pipeline.run_daily(dry_run=dry_run, auto_publish=schedule, day_key_suffix="auto" if schedule else None)
            logger.info("daily request finished", extra={"job_id": result.get("job", {}).get("id", ""), "event": "daily_request_finished"})
        except Exception:
            logger.exception("daily request failed", extra={"event": "daily_request_failed"})

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return HTMLResponse(_DASHBOARD_HTML)

    @app.get("/health")
    async def health():
        return {"ok": True, "service": "MysteryMind AI", "time": datetime.now(ZoneInfo(settings.timezone)).isoformat()}

    @app.get("/api/doctor")
    async def doctor():
        return doctor_payload(settings, db)

    @app.get("/api/jobs")
    async def jobs():
        return [safe_job(job) for job in db.recent_jobs()]

    @app.get("/api/today")
    async def today():
        return safe_job(db.get_job_for_day(today_key(settings.timezone)))

    @app.get("/api/config")
    async def get_config():
        config = publish_configuration(settings, db)
        config["oauth_client_present"] = settings.google_client_secrets_file.is_file()
        config["oauth_authorized"] = settings.google_token_file.is_file()
        config["stock_provider"] = settings.stock_provider
        config["ollama_model"] = settings.ollama_model
        return config

    @app.put("/api/config")
    async def update_config(body: ConfigurationUpdate, x_dashboard_token: str | None = Header(default=None)):
        dashboard_auth(x_dashboard_token)
        if body.auto_publish_enabled:
            if body.confirmation_phrase != "CONFIRM AUTOMATIC SCHEDULING":
                raise HTTPException(status_code=400, detail="Enter the exact confirmation phrase before enabling scheduled publishing")
            if not body.confirmed_channel.strip():
                raise HTTPException(status_code=400, detail="Enter the YouTube channel name or handle you authorized")
            if not settings.youtube_upload_enabled:
                raise HTTPException(status_code=400, detail="Set YOUTUBE_UPLOAD_ENABLED=true in local .env first")
            if not settings.google_client_secrets_file.is_file() or not settings.google_token_file.is_file():
                raise HTTPException(status_code=400, detail="Complete Desktop OAuth and verify the selected channel before enabling publishing")
            db.set_setting("confirmed_channel", body.confirmed_channel.strip())
            db.set_setting("confirmation_at", datetime.now(ZoneInfo(settings.timezone)).isoformat())
        db.set_setting("publish_time", body.publish_time)
        if body.short_publish_time:
            db.set_setting("short_publish_time", body.short_publish_time)
        db.set_setting("auto_publish_enabled", "true" if body.auto_publish_enabled else "false")
        return publish_configuration(settings, db)

    @app.post("/api/run")
    async def run_dry(background: BackgroundTasks, x_dashboard_token: str | None = Header(default=None)):
        dashboard_auth(x_dashboard_token)
        background.add_task(start_daily, True, False)
        return {"accepted": True, "mode": "dry-run", "message": "A local dry-run was queued. No YouTube upload will be attempted."}

    @app.post("/api/scheduler/trigger")
    async def scheduler_trigger(background: BackgroundTasks, x_scheduler_token: str | None = Header(default=None)):
        trigger_auth(x_scheduler_token)
        background.add_task(start_daily, False, True)
        return {"accepted": True, "message": "Daily generation request queued; scheduled publishing still requires all local gates."}

    @app.post("/api/jobs/{job_id}/retry")
    async def retry_job(job_id: str, background: BackgroundTasks, x_dashboard_token: str | None = Header(default=None)):
        dashboard_auth(x_dashboard_token)
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        if job["status"] not in {"failed", "ready", "publish_blocked"}:
            raise HTTPException(status_code=409, detail=f"Job status {job['status']} cannot be retried")
        background.add_task(start_retry, job_id)
        return {"accepted": True, "job_id": job_id, "message": "Retry queued. This action never enables publishing."}

    @app.post("/api/jobs/{job_id}/upload")
    async def upload_job(job_id: str, body: UploadRequest, background: BackgroundTasks, x_dashboard_token: str | None = Header(default=None)):
        dashboard_auth(x_dashboard_token)
        if body.confirmation_phrase != "I CERTIFY THIS UPLOAD":
            raise HTTPException(status_code=400, detail="Type I CERTIFY THIS UPLOAD after reading the YouTube upload notice")
        if not settings.youtube_upload_enabled:
            raise HTTPException(status_code=400, detail="Set YOUTUBE_UPLOAD_ENABLED=true in local .env before uploading")
        job = db.get_job(job_id)
        if not job or not job.get("output_path"):
            raise HTTPException(status_code=404, detail="Quality-passed video not found")
        if job["status"] not in {"ready", "completed_dry_run", "publish_blocked", "failed"}:
            raise HTTPException(status_code=409, detail=f"Job status {job['status']} cannot be uploaded")
        if (json.loads(job.get("result_json") or "{}")).get("asset_kind") == "short":
            raise HTTPException(status_code=409, detail="Retry the Short job so its separate scheduled upload can resume safely")
        work_dir = Path(job["output_path"]).parent
        try:
            report = json.loads((work_dir / "quality.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=409, detail="Quality report is missing or unreadable") from exc
        if not report.get("passed"):
            raise HTTPException(status_code=409, detail="All quality checks must pass before upload")
        db.update_job(job_id, status="running", stage="manual_upload_queued", upload_state="manual_upload_queued")
        background.add_task(start_upload, job_id, body.privacy_status)
        return {"accepted": True, "job_id": job_id, "privacy_status": body.privacy_status, "message": "Upload queued after quality checks. Scheduled daily publishing remains a separate opt-in."}

    def start_retry(job_id: str) -> None:
        try:
            pipeline.run_job(job_id, dry_run=False, auto_publish=False)
        except Exception:
            logger.exception("retry failed", extra={"job_id": job_id, "event": "retry_failed"})

    def start_upload(job_id: str, privacy_status: str) -> None:
        from .youtube_upload import create_upload_client
        job = db.get_job(job_id)
        if not job or not job.get("output_path"):
            return
        video = Path(job["output_path"])
        work_dir = video.parent
        try:
            episode = _load_episode(work_dir / "episode.json")
            db.update_job(job_id, status="running", stage="manual_upload", upload_state="manual_uploading")
            video_id = create_upload_client(settings, db).upload(job_id, video, work_dir / "thumbnail.jpg", episode, schedule=False, privacy_status=privacy_status)
            state = {"private": "private_uploaded", "unlisted": "unlisted_uploaded", "public": "public_uploaded"}[privacy_status]
            db.update_job(job_id, status=state, stage="complete", video_id=video_id, upload_state=state)
        except Exception as exc:
            db.update_job(job_id, status="failed", error=f"{type(exc).__name__}: {str(exc)[:1200]}")
            logger.exception("manual upload failed", extra={"job_id": job_id, "event": "manual_upload_failed"})

    @app.get("/api/logs")
    async def logs(job_id: str | None = None, limit: int = Query(default=300, ge=1, le=1000)):
        log_path = settings.log_dir / "mysterymind.log"
        if not log_path.is_file():
            return []
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-5000:]
        except OSError:
            return []
        output = []
        for line in lines:
            try:
                output.append(json.loads(redact(line)))
            except json.JSONDecodeError:
                output.append({"message": redact(line)})
        if job_id:
            output = [entry for entry in output if entry.get("job_id") == job_id]
        return output[-limit:]

    @app.get("/api/artifacts/{job_id}/{file_name}")
    async def artifact(job_id: str, file_name: str):
        from fastapi.responses import FileResponse
        if "/" in file_name or "\\" in file_name or file_name.startswith("."):
            raise HTTPException(status_code=400, detail="Invalid artifact name")
        job = db.get_job(job_id)
        if not job or not job.get("output_path"):
            raise HTTPException(status_code=404, detail="Artifact not found")
        path = (Path(job["output_path"]).parent / file_name).resolve()
        if not path.is_relative_to(settings.output_dir.resolve()) or not path.is_file():
            raise HTTPException(status_code=404, detail="Artifact not found")
        return FileResponse(path)

    return app


_DASHBOARD_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MysteryMind AI</title>
<style>
:root{color-scheme:dark;--bg:#101827;--card:#182438;--line:#2c3d55;--text:#eef5ff;--muted:#9cb0c9;--accent:#35cdbd;--danger:#ff7c87}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,-apple-system,BlinkMacSystemFont,sans-serif}main{max-width:1180px;margin:0 auto;padding:28px 18px}header{display:flex;align-items:center;justify-content:space-between;gap:16px;border-bottom:1px solid var(--line);padding-bottom:20px}h1{font-size:26px;margin:0}h2{font-size:18px;margin:0 0 14px}.sub{color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px;margin-top:18px}.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin-top:18px}.value{font-size:18px;font-weight:600}.pill{display:inline-block;border:1px solid var(--line);border-radius:99px;padding:3px 10px;font-size:12px}.ok{color:var(--accent)}.bad{color:var(--danger)}button{background:var(--accent);color:#071b20;font-weight:700;border:0;border-radius:8px;padding:10px 14px;cursor:pointer}button.secondary{background:#2a3e5a;color:var(--text)}input,select{background:#0e1725;color:var(--text);border:1px solid var(--line);border-radius:7px;padding:10px;width:100%;margin:5px 0 12px}label{color:var(--muted);font-size:13px}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:9px;border-bottom:1px solid var(--line);vertical-align:top}.toolbar{display:flex;gap:8px;flex-wrap:wrap}.log-toolbar{display:grid;grid-template-columns:minmax(220px,1fr) auto auto;gap:10px;align-items:center}.log-toolbar select{margin:0}.log-meta{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:8px 0;color:var(--muted);font-size:13px}.progress-track{height:10px;background:#0e1725;border-radius:20px;overflow:hidden;margin:12px 0}.progress-fill{height:100%;width:0;background:var(--accent);transition:width .35s ease}.log-pane{max-height:430px;min-height:180px;overflow:auto;background:#0b1220;border:1px solid var(--line);border-radius:8px;padding:12px;color:#d4e1f1;white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.6 ui-monospace,SFMono-Regular,Menlo,monospace}a{color:#78b7ff}@media(max-width:650px){header{align-items:flex-start;flex-direction:column}.log-toolbar{grid-template-columns:1fr 1fr}.log-toolbar select{grid-column:1/-1}th:nth-child(5),td:nth-child(5){display:none}}
</style></head><body><main>
<header><div><h1>MysteryMind AI</h1><div class="sub">Local documentary pipeline · Asia/Kolkata</div></div><div class="toolbar"><button id="refresh" class="secondary">Refresh</button><button id="dryrun">Start dry run</button></div></header>
<div class="grid"><section class="card"><h2>Today's topic</h2><div id="today" class="value">Loading…</div><p id="todayMeta" class="sub"></p></section><section class="card"><h2>Pipeline</h2><div id="status" class="value">Loading…</div><p id="doctor" class="sub"></p></section><section class="card"><h2>Publishing</h2><div id="publish" class="value">Loading…</div><p id="publishMeta" class="sub"></p></section></div>
<section class="card"><h2>Publishing settings</h2><p class="sub">Automatic scheduling stays off until OAuth is set up and you confirm the intended channel below. Scheduled videos are uploaded private with a future publish time only after every quality check passes. Before upload, certify that the content complies with the <a href="https://www.youtube.com/t/terms" target="_blank" rel="noreferrer">YouTube Terms of Service</a> and respects other people’s copyright and privacy rights.</p><label>Daily full-video publish time (Asia/Kolkata)</label><input id="publishTime" type="time" value="08:00"><label>Daily Short publish time (Asia/Kolkata)</label><input id="shortPublishTime" type="time" value="18:00"><label>YouTube channel name or @handle to confirm</label><input id="channel" placeholder="Example: @MysteryMindAI"><label><input id="enabled" type="checkbox" style="width:auto;margin-right:8px">Enable automatic scheduled publishing</label><br><label>Confirmation phrase: <code>CONFIRM AUTOMATIC SCHEDULING</code></label><input id="confirmPhrase" autocomplete="off" placeholder="Required when enabling"><button id="save">Save settings</button><span id="saveResult" class="sub" style="margin-left:10px"></span></section>
<section class="card"><h2>Generated episodes</h2><div style="overflow:auto"><table><thead><tr><th>Created</th><th>Topic / title</th><th>Status</th><th>YouTube schedule</th><th>Stage</th><th>Action</th></tr></thead><tbody id="jobs"></tbody></table></div></section>
<section class="card"><h2>Live job progress and detailed logs</h2><div class="log-toolbar"><select id="logJob" aria-label="Choose job logs"><option value="">All jobs</option></select><button id="logsPause" class="secondary">Pause live logs</button><button id="logsTail" class="secondary">Scroll to latest</button></div><div class="log-meta"><span id="liveJob">Loading job status…</span><span id="liveState"></span></div><div class="progress-track" aria-label="Job progress"><div id="progressFill" class="progress-fill"></div></div><div class="log-meta"><span id="progressLabel">Progress updates every 3 seconds</span><span>Sensitive prompts and narration text are omitted from logs.</span></div><pre id="logs" class="log-pane" aria-live="polite">Loading logs…</pre></section>
</main><script>
let selectedJobId=new URLSearchParams(window.location.search).get('job_id')||'';
let selectionInitialized=Boolean(selectedJobId);
let logsPaused=false;
const stageProgress={research:8,script:24,narration:43,assets:58,render:76,shorts:85,quality:92,upload:96,complete:100};
async function get(path){const r=await fetch(path);if(!r.ok)throw new Error(await r.text());return r.json()}
function token(){return prompt('Enter DASHBOARD_TOKEN from your local .env. It is not saved in this browser.')||''}
async function post(path,method='POST',body=null){const t=token();const headers={'X-Dashboard-Token':t};if(body!==null)headers['Content-Type']='application/json';const r=await fetch(path,{method,headers,body:body===null?undefined:JSON.stringify(body)});const j=await r.json();if(!r.ok)throw new Error(j.detail||'Request failed');return j}
function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function renderJobs(jobs){
 document.querySelector('#jobs').innerHTML=jobs.map(j=>{const dates=j.asset_kind==='short'?(j.publish_at_local?[`Short: ${j.publish_at_local}`]:['Short: not scheduled']):[j.publish_at_local?`Video: ${j.publish_at_local}`:'',j.shorts_publish_at_local?`Short: ${j.shorts_publish_at_local}`:''].filter(Boolean);const schedule=dates.length?dates.map(esc).join('<br>'):'—';return `<tr><td>${esc((j.created_at||'').slice(0,16).replace('T',' '))}</td><td>${esc(j.topic)}<br><span class="sub">${esc(j.id)} ${j.video_id?'· '+esc(j.video_id):''}</span></td><td><span class="pill">${esc(j.status)}</span></td><td>${schedule}</td><td>${esc(j.stage)}</td><td>${['failed','ready','publish_blocked'].includes(j.status)?`<button class="secondary" onclick="retry('${esc(j.id)}')">Retry</button>`:''}${j.output_path&&['ready','completed_dry_run','publish_blocked','failed'].includes(j.status)&&j.asset_kind!=='short'?` <button class="secondary" onclick="uploadJob('${esc(j.id)}')">Upload…</button>`:''}${j.output_path?` <a href="/api/artifacts/${encodeURIComponent(j.id)}/${encodeURIComponent(j.output_filename||'episode.mp4')}">${j.asset_kind==='short'?'Short':'Video'}</a>`:''}${j.shorts_available&&j.asset_kind!=='short'?` · <a href="/api/artifacts/${encodeURIComponent(j.id)}/episode-shorts.mp4">Short</a>`:''}</td></tr>`}).join('')||'<tr><td colspan="6">No episodes yet.</td></tr>';
 const select=document.querySelector('#logJob');
 select.innerHTML='<option value="">All jobs</option>'+jobs.map(j=>`<option value="${esc(j.id)}">${esc(j.topic)} · ${esc(j.status)} · ${esc(j.id.slice(0,8))}</option>`).join('');
 if(!selectionInitialized){selectedJobId=(jobs.find(j=>j.status==='running')||jobs[0]||{}).id||'';selectionInitialized=true;}
 if(!jobs.some(j=>j.id===selectedJobId))selectedJobId='';
 select.value=selectedJobId;
 const job=jobs.find(j=>j.id===selectedJobId);
 const live=document.querySelector('#liveJob');
 const state=document.querySelector('#liveState');
 const fill=document.querySelector('#progressFill');
 const label=document.querySelector('#progressLabel');
 if(job){const pct=stageProgress[job.stage]??0;live.textContent=`${job.topic} · ${job.id}`;state.textContent=`${job.status} · ${job.stage}${job.error?' · '+job.error:''}`;state.className=job.status==='failed'?'bad':'sub';fill.style.width=pct+'%';label.textContent=`${pct}% · Updated ${job.updated_at||job.created_at||'recently'}`;}
 else{live.textContent='All jobs';state.textContent='Select a job to inspect its current stage';state.className='sub';fill.style.width='0%';label.textContent='Progress updates every 3 seconds';}
}
function formatLog(item){
 const time=item.timestamp?new Date(item.timestamp).toLocaleTimeString('en-IN',{hour12:false}):'--:--:--';
 const context={};
 for(const key of ['attempt','purpose','model','adapter','error_type','elapsed_seconds','duration_seconds','progress_seconds','progress_percent','frame','scene','scene_count','word_count','source_count','asset_count','output_tokens','prompt_tokens','response_chars','chunk_count','bytes','passed','failed_checks','cache_hit','mode','status'])if(item[key]!==undefined)context[key]=item[key];
 if(item.exception)context.exception=item.exception;
 const where=[item.stage,item.event].filter(Boolean).join('/');
 return `${time} ${String(item.level||'info').toUpperCase()} ${where} ${item.message||''}${Object.keys(context).length?' '+JSON.stringify(context):''}`;
}
async function refreshLogs(){
 if(logsPaused)return;
 try{
  const query=selectedJobId?'?job_id='+encodeURIComponent(selectedJobId)+'&limit=500':'?limit=300';
  const entries=await get('/api/logs'+query);
  const pane=document.querySelector('#logs');
  const follow=pane.scrollHeight-pane.scrollTop-pane.clientHeight<50;
  pane.textContent=entries.map(formatLog).join('\n')||'No log entries for this selection yet.';
  if(follow)pane.scrollTop=pane.scrollHeight;
  const active=entries.filter(item=>item.job_id===selectedJobId);
  const latest=active.at(-1);
  const label=document.querySelector('#progressLabel');
  if(latest?.event==='llm_generation_progress')label.textContent=`Model generating ${latest.purpose||'JSON'} · ${latest.elapsed_seconds||0}s · ${latest.response_chars||0} characters emitted`;
  else if(latest?.event==='ffmpeg_render_progress'){
   label.textContent=`FFmpeg render ${latest.progress_percent??'…'}% · ${latest.progress_seconds||0}s rendered · ${latest.elapsed_seconds||0}s elapsed`;
   if(latest.progress_percent!==null&&latest.progress_percent!==undefined)document.querySelector('#progressFill').style.width=(76+latest.progress_percent*.16)+'%';
  }
  else if(['tts_scene_started','tts_scene_completed'].includes(latest?.event))label.textContent=`Narration scene ${latest.scene||0}/${latest.scene_count||0} · ${latest.event==='tts_scene_started'?'in progress':'completed'}`;
  else if(['research_adapter_started','research_adapter_completed','research_adapter_failed'].includes(latest?.event))label.textContent=`Research adapter ${latest.adapter||''} · ${latest.event.replace('research_adapter_','')}`;
  else if(latest)label.textContent=`${latest.stage||'job'} · ${latest.message||latest.event||'working'}`;
 }catch(e){document.querySelector('#logs').textContent='Unable to load logs: '+e.message;}
}
async function refresh(){
 try{
  const [today,jobs,config,doctor]=await Promise.all([get('/api/today'),get('/api/jobs'),get('/api/config'),get('/api/doctor')]);
  document.querySelector('#today').textContent=today?today.topic:'No job yet';
  document.querySelector('#todayMeta').textContent=today?`${today.category} · ${today.day_key}`:'Start a dry run to create today’s topic';
  document.querySelector('#status').innerHTML=doctor.ok?'<span class="ok">Ready for configured stages</span>':'<span class="bad">Setup needed</span>';
  document.querySelector('#doctor').textContent=doctor.checks.filter(x=>!x.ok&&x.required).map(x=>x.name+': '+x.detail).join(' · ')||'Required local tools are available';
  document.querySelector('#publish').textContent=config.effective_enabled?'Automatic scheduling enabled':'Automatic scheduling disabled';
  document.querySelector('#publishMeta').textContent=`${config.publish_time} ${config.timezone} · Channel: ${config.confirmed_channel||'not confirmed'} · OAuth: ${config.oauth_authorized?'authorized':'not authorized'}`;
  document.querySelector('#publishTime').value=config.publish_time;
  document.querySelector('#shortPublishTime').value=config.short_publish_time;
  document.querySelector('#channel').value=config.confirmed_channel||'';
  document.querySelector('#enabled').checked=config.auto_publish_enabled;
  renderJobs(jobs);
 }catch(e){document.querySelector('#doctor').textContent=e.message;}
}
async function retry(id){try{await post('/api/jobs/'+encodeURIComponent(id)+'/retry');selectedJobId=id;selectionInitialized=true;await refresh();await refreshLogs();}catch(e){alert(e.message)}}
async function uploadJob(id){const privacy=prompt('Choose privacy status: private, unlisted, or public. Type one value.','private');if(!['private','unlisted','public'].includes(privacy))return;alert('Before upload: certify that this content complies with the YouTube Terms of Service and respects other people’s copyright and privacy rights.');const phrase=prompt('Type exactly: I CERTIFY THIS UPLOAD');if(phrase!=='I CERTIFY THIS UPLOAD')return;try{await post('/api/jobs/'+encodeURIComponent(id)+'/upload','POST',{privacy_status:privacy,confirmation_phrase:phrase});alert('Upload queued after saved quality checks.');await refresh()}catch(e){alert(e.message)}}
document.querySelector('#logJob').onchange=e=>{selectedJobId=e.target.value;selectionInitialized=true;refresh();refreshLogs()};
document.querySelector('#logsPause').onclick=()=>{logsPaused=!logsPaused;document.querySelector('#logsPause').textContent=logsPaused?'Resume live logs':'Pause live logs';if(!logsPaused)refreshLogs()};
document.querySelector('#logsTail').onclick=()=>{const pane=document.querySelector('#logs');pane.scrollTop=pane.scrollHeight};
document.querySelector('#refresh').onclick=refresh;
document.querySelector('#dryrun').onclick=async()=>{try{await post('/api/run');alert('Dry run queued.');await refresh()}catch(e){alert(e.message)}};
document.querySelector('#save').onclick=async()=>{try{const enabled=document.querySelector('#enabled').checked;const result=await post('/api/config','PUT',{publish_time:document.querySelector('#publishTime').value,short_publish_time:document.querySelector('#shortPublishTime').value,auto_publish_enabled:enabled,confirmed_channel:document.querySelector('#channel').value,confirmation_phrase:document.querySelector('#confirmPhrase').value});document.querySelector('#saveResult').textContent=result.effective_enabled?'Saved; scheduling is enabled.':'Saved; scheduling remains disabled.';document.querySelector('#confirmPhrase').value='';await refresh()}catch(e){document.querySelector('#saveResult').textContent=e.message}};
refresh();refreshLogs();setInterval(refresh,5000);setInterval(refreshLogs,3000);
</script></body></html>"""
