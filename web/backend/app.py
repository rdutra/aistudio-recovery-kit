"""Local-only, game-neutral AIStudio control center and managed queue."""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.request import urlopen

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parents[2]
STATE = Path(os.environ.get("AISTUDIO_STATE_DIR", str(ROOT / ".studio"))).expanduser().resolve()
OUTPUTS = ROOT / "outputs"
SKILLS = ROOT / ".agents/skills"
DIST = ROOT / "web/frontend/dist"
PHOSPHENE = "http://127.0.0.1:8198/status"
ACE = "http://127.0.0.1:8001/health"
MEDIA = {".png":"image/png", ".jpg":"image/jpeg", ".jpeg":"image/jpeg", ".webp":"image/webp",
         ".gif":"image/gif", ".mp4":"video/mp4", ".webm":"video/webm",
         ".wav":"audio/wav", ".mp3":"audio/mpeg", ".ogg":"audio/ogg", ".flac":"audio/flac"}
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", "decoded_frames", "frames", "source_frames"}
REPORTS = ("manifest.json", "generation-manifest.json", "qc_report.json", "report.json",
           "validation-report.json", "generation_manifest.json")
app = FastAPI(title="AIStudio Control Center", version="0.9.0", docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def protect_local_api(request: Request, call_next):
    # No cross-origin writes, including requests from untrusted websites.
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("x-aistudio") != "1":
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail":"Missing local application header"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin not in {f"http://{request.headers.get('host')}", f"https://{request.headers.get('host')}"}:
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail":"Cross-origin writes are forbidden"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@contextmanager
def db():
    STATE.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(STATE / "studio.sqlite3", timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, root TEXT NOT NULL UNIQUE, asset_root TEXT, created_at TEXT NOT NULL, engine TEXT NOT NULL DEFAULT 'generic')")
            if not any(r["name"]=="engine" for r in conn.execute("PRAGMA table_info(projects)")):
                conn.execute("ALTER TABLE projects ADD COLUMN engine TEXT NOT NULL DEFAULT 'generic'")
            yield conn
    finally:
        conn.close()


Engine = Literal["generic","godot","unity","unreal","phaser","gamemaker","renpy","custom"]

class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    root: str = Field(min_length=1, max_length=4096)
    asset_root: str | None = Field(default=None, max_length=4096)
    engine: Engine = "generic"

class ProjectEngineInput(BaseModel):
    engine: Engine


def directory(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise HTTPException(422, "Use an absolute directory path or ~/...")
    try:
        path = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise HTTPException(422, "Directory does not exist")
    if not path.is_dir():
        raise HTTPException(422, "Directory does not exist")
    return path


@app.get("/api/projects")
def projects():
    with db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY name COLLATE NOCASE")]


@app.post("/api/projects", status_code=201)
def add_project(payload: ProjectInput):
    root = directory(payload.root)
    assets = directory(payload.asset_root) if payload.asset_root else None
    if not payload.name.strip():
        raise HTTPException(422, "Project name cannot be blank")
    if assets and (assets==OUTPUTS.resolve() or not (assets.is_relative_to(root) or assets.is_relative_to(OUTPUTS.resolve()))):
        raise HTTPException(422, "Asset directory must be inside the project or AIStudio outputs")
    with db() as conn:
        try:
            cur = conn.execute("INSERT INTO projects(name,root,asset_root,created_at,engine) VALUES(?,?,?,?,?)",
                               (payload.name.strip(), str(root), str(assets) if assets else None,
                                datetime.now(timezone.utc).isoformat(),payload.engine))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Project directory is already registered")
        return dict(conn.execute("SELECT * FROM projects WHERE id=?", (cur.lastrowid,)).fetchone())


@app.post("/api/projects/{project_id}/engine")
def update_project_engine(project_id:int,payload:ProjectEngineInput):
    with db() as conn:
        if not conn.execute("UPDATE projects SET engine=? WHERE id=?",(payload.engine,project_id)).rowcount:
            raise HTTPException(404,"Project not found")
        return dict(conn.execute("SELECT * FROM projects WHERE id=?",(project_id,)).fetchone())

import pipeline_settings as pipeline_config

class PipelineSettingsInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    chatgpt_image_enabled: StrictBool
    terra_validation_enabled: StrictBool
    rigged_animation_enabled: StrictBool | None = None
    version: str = Field(pattern=r'^[0-9a-f]{64}$')

def pipeline_project(project_id):
    with db() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id=?",(project_id,)).fetchone():raise HTTPException(404,"Project not found")

@app.get("/api/projects/{project_id}/pipeline-settings")
def get_pipeline_settings(project_id:int):
    pipeline_project(project_id)
    try:return pipeline_config.read(ROOT,STATE,project_id)
    except (LookupError,FileNotFoundError) as e:raise HTTPException(404,str(e))
    except (OSError,ValueError) as e:raise HTTPException(422,str(e))

@app.post("/api/projects/{project_id}/pipeline-settings")
def update_pipeline_settings(project_id:int,payload:PipelineSettingsInput):
    pipeline_project(project_id)
    try:return pipeline_config.save(ROOT,STATE,project_id,payload.model_dump())
    except (LookupError,FileNotFoundError) as e:raise HTTPException(404,str(e))
    except RuntimeError as e:raise HTTPException(409,str(e))
    except (OSError,ValueError) as e:raise HTTPException(422,str(e))

@app.delete("/api/projects/{project_id}")
def remove_project(project_id: int):
    with db() as conn:
        cur = conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
        if not cur.rowcount:
            raise HTTPException(404, "Project not found")
    return {"removed": True}  # Never deletes any project files.


def probe(url: str):
    try:
        with urlopen(url, timeout=6 if url == PHOSPHENE else 2) as response:
            data = json.loads(response.read(8 * 1024 * 1024))
            return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def scheduler_state():
    lock = ROOT / "tools/.gpu-job-scheduler.lock"
    try:
        with lock.open("rb") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return "held"
            fcntl.flock(f, fcntl.LOCK_UN)
            return "free"
    except FileNotFoundError:
        return "not_initialized"
    except OSError:
        return "unknown"


def select(data, keys):
    return {k:data[k] for k in keys if isinstance(data, dict) and k in data and isinstance(data[k], (str, int, float, bool, type(None)))}


def render_job(item, group):
    if not isinstance(item, dict):
        return None
    p = item.get("progress") or {}
    params = item.get("params") or {}
    return {**select(item, ("id","title","status","queued_at","started_at","finished_at","elapsed_sec")),
            "engine": select(params, ("engine","mode","quality","h3_quality")),
            "group":group,
            "progress":select(p, ("phase","phase_label","pct","elapsed_sec","remaining_sec","eta_sec","denoise_step","denoise_total")),
            "has_error":bool(item.get("error"))}


@app.get("/api/status")
def status():
    with ThreadPoolExecutor(max_workers=2) as pool:
        p = pool.submit(probe, PHOSPHENE)
        a = pool.submit(probe, ACE)
        ph, ace = p.result(), a.result()
    raw = ph or {}
    gpu = select(raw.get("gpu"), ("busy","outside_queue","holder"))
    memory = select(raw.get("memory"), ("total_gb","used_gb","pressure_pct","swap_gb","pressure_level"))
    jobs = []
    if raw.get("current"):
        jobs.append(render_job(raw["current"], "current"))
    for group in ("queue", "history"):
        values = raw.get(group)
        if isinstance(values, list):
            jobs.extend(render_job(item, group) for item in values[:50])
    disk = shutil.disk_usage(ROOT)
    return {"timestamp":datetime.now(timezone.utc).isoformat(), "scheduler":scheduler_state(),
            "phosphene":{"reachable":ph is not None, "gpu":gpu, "memory":memory,
                         **select(raw, ("running","paused","paused_reason"))},
            "ace_step":{"reachable":ace is not None},
            "disk":{"free_gib":round(disk.free/2**30,1),"total_gib":round(disk.total/2**30,1)},
            "jobs":[j for j in jobs if j is not None],
            "skills":sum((p/"SKILL.md").is_file() for p in SKILLS.iterdir()) if SKILLS.is_dir() else 0}


def asset_root(project_id: int | None):
    if project_id is None:
        return OUTPUTS.resolve()
    with db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown project")
    root=Path(row["root"])
    if root.resolve()!=root or not root.is_dir():
        raise HTTPException(403, "Registered project root changed")
    # Missing optional asset_root means conventional repository assets, never shared outputs.
    if not row["asset_root"]:
        base=root/"assets"
        if base.is_symlink() or not base.resolve().is_relative_to(root):
            raise HTTPException(403, "Project asset directory escaped repository")
        return base
    base = Path(row["asset_root"]).resolve()
    if str(base) != row["asset_root"] or base==OUTPUTS.resolve() or not (base.is_relative_to(root) or base.is_relative_to(OUTPUTS.resolve())):
        raise HTTPException(403, "Registered asset root changed or is shared")
    return base


def safe_file(base: Path, relative: str, extensions: set[str] | dict):
    p = Path(relative)
    if p.is_absolute() or ".." in p.parts:
        raise HTTPException(404, "Asset not found")
    candidate = base / p
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        raise HTTPException(404, "Asset not found")
    if not resolved.is_relative_to(base) or resolved.suffix.lower() not in extensions or not resolved.is_file():
        raise HTTPException(404, "Asset not found")
    return resolved


def kind(path: Path):
    return MEDIA[path.suffix.lower()].split("/")[0]


def scan_assets(base: Path, search: str = "", media_type: str = "", limit: int = 100):
    items, scanned, truncated = [], 0, False
    for folder, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
        for name in files:
            scanned += 1
            if scanned > 30000:
                truncated = True
                break
            p = Path(folder) / name
            if p.suffix.lower() not in MEDIA or p.is_symlink():
                continue
            rel = str(p.relative_to(base))
            if search.casefold() not in rel.casefold() or (media_type and kind(p) != media_type):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            items.append({"path":rel,"name":p.name,"kind":kind(p),"bytes":st.st_size,"modified":st.st_mtime,
                          "category":p.relative_to(base).parts[0]})
        if truncated:
            break
    items.sort(key=lambda v: (-v["modified"], v["path"]))
    return {"items":items[:limit],"matched":len(items),"scanned":scanned,"truncated":truncated}


@app.get("/api/assets")
def assets(project_id: int | None = None, q: str = Query("", max_length=200),
           media_type: str = Query("", pattern="^(|image|audio|video)$"), limit: int = Query(120,ge=1,le=300)):
    base=asset_root(project_id)
    return {**scan_assets(base, q, media_type, limit),"root":str(base),"project_id":project_id,"directory_exists":base.is_dir()}


@app.get("/api/assets/media")
def media(path: str, project_id: int | None = None):
    p = safe_file(asset_root(project_id), path, MEDIA)
    return FileResponse(p, media_type=MEDIA[p.suffix.lower()])


@app.get("/api/assets/detail")
def asset_detail(path: str, project_id: int | None = None):
    base = asset_root(project_id)
    p = safe_file(base, path, MEDIA)
    result = []
    candidates = dict.fromkeys([p.with_suffix(".json"), *(p.parent/n for n in REPORTS)])
    for candidate in candidates:
        try:
            target = candidate.resolve(strict=True)
            if not target.is_relative_to(base) or target.stat().st_size > 512*1024:
                continue
            data = json.loads(target.read_text())
            if not isinstance(data, dict):
                continue
            # Only small known fields; never expose arbitrary command lines, credentials or paths.
            fields = select(data, ("id","status","overall_status","approval_status","production_approval","revision",
                                   "engine","model","preset","seed","fps","frame_count","duration","width","height","loop"))
            checks = data.get("checks")
            if isinstance(checks, list):
                fields["checks"] = [select(c, ("id","name","status","severity")) for c in checks[:100] if isinstance(c, dict)]
            result.append({"name":target.name,"fields":fields})
        except (OSError, ValueError, RuntimeError):
            continue
    return {"path":path,"reports":result}


def skill_catalog():
    # Shared data file; no user-supplied executable or path.
    path=ROOT/".agents/skill-packs.json"
    return json.loads(path.read_text()) if path.is_file() else {"packs":[],"engines":[]}

@app.get("/api/skill-packs")
def skill_packs():return skill_catalog()

@app.get("/api/skills")
def skills():
    entries = []
    families={n:p["id"] for p in skill_catalog()["packs"] for n in p["skills"]}
    if SKILLS.is_dir():
        for directory in sorted(SKILLS.iterdir()):
            p = directory / "SKILL.md"
            if directory.is_symlink() or not p.is_file():
                continue
            text = p.read_text(encoding="utf-8")
            header = text.split("---", 2)
            desc = ""
            if len(header) == 3:
                m = re.search(r"(?m)^description:\s*(.*(?:\n[ \t]+[^\n]*)*)", header[1])
                if m:
                    desc = " ".join(m.group(1).replace(">", "", 1).split())[:400]
            installed = Path.home()/".agents/skills"/directory.name
            entries.append({"name":directory.name,"description":desc,"pack":families.get(directory.name,"unclassified"),
                            "linked":installed.is_symlink() and installed.resolve()==directory.resolve()})
    return entries


@app.get("/api/skills/{name}")
def skill(name: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise HTTPException(404, "Skill not found")
    p = safe_file(SKILLS.resolve(), f"{name}/SKILL.md", {".md"})
    return {"name":name,"markdown":p.read_text(encoding="utf-8")[:150000]}




# Persistent studio queue is separate from the upstream engine queue.
from studio_jobs import Store, Submit, Reorder, Review, Resume, Correction, ImageCorrection

def studio_store():
    return Store(ROOT, STATE)

@app.get("/api/queue")
def studio_queue():
    from queue_labels import enrich
    store=studio_store()
    return enrich(store,store.listing())

@app.get("/api/queue/archived")
def archived_studio_jobs():
    return studio_store().archived()

@app.post("/api/queue/archive-rejected")
def archive_rejected_studio_jobs():
    return studio_store().archive_rejected()

@app.post("/api/queue/{job_id}/restore")
def restore_studio_job(job_id:str):
    return studio_store().restore_archived(job_id)

@app.post("/api/queue/submit", status_code=201)
def submit_studio_job(payload: Submit):
    return studio_store().submit(payload)

@app.post("/api/queue/reorder")
def reorder_studio_queue(payload: Reorder):
    return studio_store().reorder(payload.ids)

@app.post("/api/queue/pause")
def pause_studio_queue():
    return studio_store().pause()

@app.post("/api/queue/resume")
def resume_studio_queue(payload: Resume):
    return studio_store().resume(payload.reconciled)

@app.post("/api/queue/{job_id}/cancel")
def cancel_studio_job(job_id: str):
    return studio_store().cancel(job_id)

@app.get("/api/queue/corrections")
def list_rig_corrections():
    return studio_store().corrections()

@app.post("/api/queue/{job_id}/correction", status_code=201)
def submit_rig_correction(job_id: str, payload: Correction):
    return studio_store().correct(job_id,payload)

@app.get("/api/queue/wizard-images")
def wizard_images(project_id:int|None=None):
    return studio_store().wizard_images(project_id)

@app.post("/api/queue/{job_id}/media-correction", status_code=201)
@app.post("/api/queue/{job_id}/image-correction", status_code=201)
def correct_studio_image(job_id:str, payload:ImageCorrection):
    return studio_store().correct_image(job_id,payload)

@app.post("/api/queue/{job_id}/animation-correction-draft")
def animation_correction_draft(job_id:str):
    return studio_store().animation_correction_draft(job_id)

import auto_rig
class AutoRigInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    project_id:int
    character:str=Field(pattern="^[A-Za-z0-9_-]{1,80}$")
    garment:Literal["trousers","skirt"]
    landmarks:dict[str,list[float]]
    mask_png:str|None=Field(default=None,max_length=25165824)

@app.get("/api/queue/{job_id}/rig-landmarks")
def rig_landmarks(job_id:str,project_id:int):
    return auto_rig.analyze(studio_store(),job_id,project_id)

@app.post("/api/queue/{job_id}/build-rig",status_code=201)
def build_approved_rig(job_id:str,payload:AutoRigInput):
    return auto_rig.build(studio_store(),job_id,payload.project_id,payload.character,payload.garment,payload.landmarks,payload.mask_png)

@app.get("/api/rig-imports/{name}/landmarks")
def imported_rig_landmarks(name:str,project_id:int):
    store=studio_store()
    return auto_rig.analyze_source(store,auto_rig.imported_source(store,name,project_id))

class ImportedRigInput(AutoRigInput):
    reviewed:StrictBool

@app.post("/api/rig-imports/{name}/build",status_code=201)
def build_imported_rig(name:str,payload:ImportedRigInput):
    if not payload.reviewed:
        raise HTTPException(422,"Review the imported image before building")
    store=studio_store()
    source=auto_rig.imported_source(store,name,payload.project_id)
    return auto_rig.build_source(store,source,payload.project_id,payload.character,
                                 payload.garment,payload.landmarks,payload.mask_png)

@app.get("/api/rig-imports/{name}/image")
def imported_rig_image(name:str,project_id:int):
    source=auto_rig.imported_source(studio_store(),name,project_id)
    path=Path(source["path"])
    return FileResponse(path,media_type=MEDIA[path.suffix.lower()])

@app.get("/api/queue/{job_id}/approved-image")
def approved_studio_image(job_id:str):
    return studio_store().approved_image(job_id)

@app.post("/api/queue/{job_id}/retry", status_code=201)
def retry_studio_job(job_id: str):
    return studio_store().retry(job_id)

@app.post("/api/queue/{job_id}/review")
def review_studio_job(job_id: str, payload: Review):
    return studio_store().review(job_id,payload)

@app.get("/api/queue/{job_id}/events")
def studio_job_events(job_id: str):
    return studio_store().events(job_id)

@app.get("/api/queue/{job_id}/log")
def studio_job_log(job_id: str):
    store=studio_store()
    store.get(job_id)
    p=store.output_dir(job_id)/"attempt.log"
    if not p.is_file() or p.is_symlink():return {"log":""}
    with p.open("rb") as f:
        f.seek(max(0,p.stat().st_size-32768))
        text=f.read(32768).decode(errors="replace")
    text=re.sub(r"(?i)Bearer\s+\S+","Bearer [redacted]",text)
    text=re.sub(r"(?i)(api[_-]?key|access[_-]?token|password|secret)([\s:=]+)\S+",r"\1\2[redacted]",text)
    return {"log":text}

@app.get("/api/queue/{job_id}/media")
def studio_job_media(job_id: str, path: str):
    store=studio_store()
    job=store.get(job_id)
    if not any(a["path"]==path for a in job["artifacts"] or []):
        raise HTTPException(404,"Candidate media not found")
    p=safe_file(store.output_dir(job_id).resolve(),path,MEDIA)
    return FileResponse(p,media_type=MEDIA[p.suffix.lower()])

from external_queues import snapshots as external_queue_snapshots, action as external_queue_action, candidate as external_queue_candidate
from typing import Literal
from pydantic import ConfigDict

class ExternalAction(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action:Literal["pause","resume","reorder","hold","release","cancel_active","review"]
    token:str=Field(default="",max_length=128)
    job_id:str|None=Field(default=None,max_length=200)
    target_id:str|None=Field(default=None,max_length=200)
    decision:Literal["approve","reject"]|None=None
    notes:str=Field(default="",max_length=1800)
    digest:str=Field(default="",max_length=64)

@app.get("/api/external-queues")
def external_queues():
    return external_queue_snapshots(STATE)

@app.post("/api/external-queues/{source}/action")
def external_action(source:str,payload:ExternalAction):
    import subprocess
    try:return external_queue_action(STATE,source,payload.model_dump())
    except LookupError as exc:raise HTTPException(404,str(exc))
    except (ValueError,OSError,KeyError,subprocess.SubprocessError) as exc:raise HTTPException(409,str(exc)[:400])

@app.get("/api/external-queues/{source}/candidate")
def external_candidate(source:str,job_id:str=Query(...,max_length=200)):
    import subprocess
    try:
        c=external_queue_candidate(STATE,source,job_id)
        for p in c["previews"]:safe_file(OUTPUTS.resolve(),p["path"],MEDIA)
        return c
    except LookupError as exc:raise HTTPException(404,str(exc))
    except (ValueError,OSError,KeyError,subprocess.SubprocessError) as exc:raise HTTPException(409,str(exc)[:400])

import engine_services
class EngineAction(BaseModel):
    model_config=ConfigDict(extra="forbid")
    operation:Literal["start","stop"]
@app.get("/api/engines")
def engines():return engine_services.status(studio_store())
@app.post("/api/engines/{engine}/action")
def engine_action(engine:str,payload:EngineAction):
    try:return engine_services.action(studio_store(),engine,payload.operation)
    except (ValueError,OSError) as exc:raise HTTPException(409,str(exc)[:400])

import validation_workspace as validation
from fastapi.responses import PlainTextResponse
class ValidationDecision(BaseModel):
    model_config=ConfigDict(extra="forbid")
    id:str=Field(min_length=1,max_length=200)
    digest:str=Field(pattern="^[0-9a-f]{64}$")
    decision:Literal["approve","reject","prepare"]
    notes:str=Field(default="",max_length=1800)
    landmarks:dict[str,float]|None=None

def validation_call(fn,*args):
    import subprocess
    try:return fn(*args)
    except LookupError as exc:raise HTTPException(404,str(exc))
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as exc:raise HTTPException(409,str(exc)[:500])

@app.get("/api/validation/sources")
def validation_sources(project_id:int|None=None):return validation_call(validation.sources,STATE,project_id)

@app.get("/api/validation/{source}/catalog")
def validation_catalog(source:str):return validation_call(validation.catalog,STATE,source)

@app.get("/api/validation/{source}/detail")
def validation_detail(source:str,item:str=Query(...,max_length=200)):
    return validation_call(validation.detail,STATE,source,item,OUTPUTS)

@app.post("/api/validation/{source}/decision")
def validation_decision(source:str,payload:ValidationDecision):
    result=validation_call(validation.decision,STATE,source,payload.model_dump(exclude_none=True))
    if payload.decision in ('approve','prepare'):
        # The owner decision is already durable. Best-effort immediate dispatch
        # refresh prevents approvals waiting behind queued GPU renders.
        import production_dispatch as dispatch
        try:
            if any(e.get('id')==source and e.get('unified') is True for e in dispatch.entries(STATE)):
                dispatch.sync(studio_store())
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning('Saved owner decision; immediate queue promotion failed: %s',exc)
            result['message']+=' Decision saved; immediate queue refresh unavailable. Worker reconciliation is still required.'
    return result

@app.get("/api/validation/{source}/report")
def validation_report(source:str,item:str=Query(...,max_length=200),path:str=Query(...,max_length=4096),digest:str=Query(...,pattern="^[0-9a-f]{64}$")):
    c=validation_call(validation.detail,STATE,source,item,OUTPUTS)
    if c["digest"]!=digest:raise HTTPException(409,"Review changed; refresh")
    a=next((a for a in c["assets"] if a["path"]==path and a["role"]=="report"),None)
    if not a:raise HTTPException(404,"Report not part of this review")
    p=safe_file(OUTPUTS.resolve(),path,{".json"})
    if p.stat().st_size>2*1024*1024:raise HTTPException(413,"Report exceeds inspection limit")
    from studio_jobs import sha
    if sha(p)!=a["sha256"]:raise HTTPException(409,"Report changed; refresh review")
    # Return data as text, never active HTML. Redact known secret-looking keys.
    def clean(value):
        if isinstance(value,dict):return {k:("[redacted]" if re.search(r"(?i)(api[_-]?key|access[_-]?token|password|secret|authorization|review[_-]?pin|csrf)",k) else clean(v)) for k,v in value.items()}
        if isinstance(value,list):return [clean(v) for v in value]
        return value
    try:return PlainTextResponse(json.dumps(clean(json.loads(p.read_text())),indent=2,ensure_ascii=False))
    except (ValueError,OSError):raise HTTPException(409,"Report unavailable")

@app.get("/api/validation-media")
def validation_media(path:str=Query(...,max_length=4096),sha256:str=Query(...,pattern="^[0-9a-f]{64}$")):
    from studio_jobs import sha
    p=safe_file(OUTPUTS.resolve(),path,MEDIA)
    if sha(p)!=sha256:raise HTTPException(409,"Preview changed; refresh review")
    return FileResponse(p,media_type=MEDIA[p.suffix.lower()])

@app.get("/api/validation/{source}/operations")
def validation_operations(source:str):return validation_call(validation.operations,STATE,source)



import coverage_registry as coverage
class CoveragePlaytest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    id:str=Field(pattern=r"^[a-zA-Z0-9_-]{1,160}$")
    digest:str=Field(pattern=r"^[0-9a-f]{64}$")
    note:str=Field(min_length=1,max_length=1800)
def coverage_project(project_id):
    with db() as conn:
        p=conn.execute("SELECT * FROM projects WHERE id=?",(project_id,)).fetchone()
        if not p:raise HTTPException(404,"Project not found")
        return dict(p)
@app.get("/api/projects/{project_id}/coverage")
def project_coverage(project_id:int):
    return coverage.report(studio_store(),coverage_project(project_id))
@app.post("/api/projects/{project_id}/coverage/requirements")
def coverage_requirement(project_id:int,payload:coverage.Requirement):
    p=coverage_project(project_id)
    try:
        for path in payload.manifests+[x.path for x in payload.probes]:coverage.scoped(Path(p["root"]).resolve(),path)
    except (ValueError,OSError) as exc:raise HTTPException(422,str(exc))
    with studio_store().tx() as c:coverage.upsert(c,p,payload)
    return {"saved":payload.id}
@app.post("/api/projects/{project_id}/coverage/playtest")
def coverage_playtest(project_id:int,payload:CoveragePlaytest):
    p=coverage_project(project_id);store=studio_store()
    row=next((r for r in coverage.report(store,p)["rows"] if r["id"]==payload.id),None)
    if not row or row["digest"]!=payload.digest or not row["installed"] or row["binding"]!="matched" or row["provenance"] in ("different_revision","rejected_revision") or row["status"] in ("obsolete","deferred","invalid_evidence"):
        raise HTTPException(409,"Coverage evidence changed or is not eligible for a playtest record")
    if not payload.note.strip():raise HTTPException(422,"Record what you actually tested")
    with store.tx() as c:
        current=c.execute("SELECT definition FROM coverage_requirements WHERE project_root=? AND id=?",(p["root"],payload.id)).fetchone()
        if not current or coverage.Requirement.model_validate_json(current[0]).model_dump()!=coverage.Requirement.model_validate({k:row[k] for k in coverage.Requirement.model_fields}).model_dump():raise HTTPException(409,"Requirement changed")
        c.execute("UPDATE coverage_requirements SET playtest_digest=?,playtest_note=?,playtested_at=? WHERE project_root=? AND id=?",(payload.digest,payload.note,datetime.now(timezone.utc).isoformat(),p["root"],payload.id))
    return {"recorded":payload.id}


import godot_publishing as publisher
class PublishRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    source:str=Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    item:str=Field(pattern=r"^[a-zA-Z0-9_-]{1,200}$")
    digest:str=Field(pattern=r"^[0-9a-f]{64}$")
class PublishApply(PublishRequest):
    plan_digest:str=Field(pattern=r"^[0-9a-f]{64}$")

@app.post("/api/projects/{project_id}/publishing/preview")
def publishing_preview(project_id:int,payload:PublishRequest):
    return validation_call(publisher.preview,studio_store(),coverage_project(project_id),payload.source,payload.item,payload.digest)

@app.post("/api/projects/{project_id}/publishing/apply")
def publishing_apply(project_id:int,payload:PublishApply):
    return validation_call(publisher.publish,studio_store(),coverage_project(project_id),payload.source,payload.item,payload.digest,payload.plan_digest)

import animation_editor as editor
class AnimationEditorInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    project_id:int|None=None
    spec:dict
class AnimationEditorSubmit(AnimationEditorInput):
    correction_job:str|None=Field(default=None,pattern="^[0-9a-f]{32}$")
    title:str=Field(min_length=1,max_length=160)
    digest:str=Field(pattern="^[0-9a-f]{64}$")
@app.post("/api/reference-images/import", status_code=201)
async def import_reference_image(request: Request, name: str=Query(..., max_length=200)):
    from uuid import uuid4
    from studio_jobs import IMAGE
    suffix=Path(name).suffix.lower()
    if suffix not in IMAGE:
        raise HTTPException(422, "Choose a PNG, JPEG or WebP image")
    data=bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>50*1024**2:
            raise HTTPException(413, "Image exceeds 50 MiB")
    valid = (
        suffix==".png" and data.startswith(b"\x89PNG\r\n\x1a\n") and len(data)>=24
        or suffix in (".jpg",".jpeg") and data.startswith(b"\xff\xd8\xff") and len(data)>=4
        or suffix==".webp" and data[:4]==b"RIFF" and data[8:12]==b"WEBP" and len(data)>=16
    )
    if not valid:
        raise HTTPException(422, "Image contents do not match the selected format")
    folder=ROOT/"outputs"/"reference-imports"
    folder.mkdir(parents=True,exist_ok=True)
    if not folder.resolve().is_relative_to((ROOT/"outputs").resolve()):
        raise HTTPException(409, "Reference import directory is outside studio outputs")
    path=folder/(uuid4().hex+suffix)
    with path.open("xb") as out: out.write(data)
    return {"path":str(path.resolve()),"name":Path(name).name}

@app.get("/api/animation-editor/files")
def animation_files(project_id:int|None=None,scope:Literal["project","outputs"]="outputs",directory:str=Query("",max_length=4096),kind:Literal["image","palette"]="image"):
    return validation_call(editor.browse,studio_store(),project_id,scope,directory,kind)
@app.get("/api/animation-editor/image")
def animation_image(path:str=Query(...,max_length=4096),project_id:int|None=None):
    from studio_jobs import IMAGE
    p=validation_call(editor.resolve_input,studio_store(),project_id,path,IMAGE)
    return FileResponse(p,media_type=MEDIA[p.suffix.lower()])
@app.get("/api/animation-editor/palette")
def animation_palette(path:str=Query(...,max_length=4096),project_id:int|None=None):
    return validation_call(editor.palette_info,studio_store(),project_id,path)
@app.post("/api/animation-editor/validate")
def animation_validate(payload:AnimationEditorInput):
    return validation_call(editor.validate,studio_store(),payload.project_id,payload.spec)
@app.post("/api/animation-editor/submit",status_code=201)
def animation_submit(payload:AnimationEditorSubmit):
    return validation_call(editor.submit,studio_store(),payload.project_id,payload.title,payload.spec,payload.digest,payload.correction_job)

import rig_editor
class RigEditorInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    project_id:int|None=None
    source:str=Field(max_length=4096)
    clip:dict
    title:str=Field(min_length=1,max_length=160)
    source_digest:str=Field(pattern="^[0-9a-f]{64}$")
class RigSavedInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    project_id:int|None=None
    source:str=Field(max_length=4096)
    source_digest:str=Field(pattern="^[0-9a-f]{64}$")
    title:str=Field(min_length=1,max_length=160)

@app.post("/api/rig-editor/queue-saved",status_code=201)
def rig_queue_saved(payload:RigSavedInput):
    return validation_call(rig_editor.queue_saved,studio_store(),payload.project_id,payload.source,payload.source_digest,payload.title)

import rig_occlusion

class RigOcclusionInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    project_id:int|None=None
    source:str=Field(max_length=4096)
    source_digest:str=Field(pattern="^[0-9a-f]{64}$")
    part:str=Field(max_length=80)
    operation:Literal["suggest","stress","save"]
    png:str|None=Field(default=None,max_length=12*1024*1024)

@app.post("/api/rig-editor/occlusion")
def rig_occlusion_repair(payload:RigOcclusionInput):
    return validation_call(rig_occlusion.repair,studio_store(),payload.project_id,payload.source,payload.source_digest,payload.part,payload.operation,payload.png)

@app.get("/api/rig-editor/reviews")
def rig_reviews(project_id:int|None=None,status:Literal["review","approved","rejected","superseded","in_progress","all"]="review"):
    return studio_store().rig_reviews(project_id,status)

@app.get("/api/rig-editor/catalog")
def rig_catalog(project_id:int|None=None):
    return validation_call(rig_editor.catalog,studio_store(),project_id)
@app.get("/api/rig-editor/load")
def rig_load(path:str=Query(...,max_length=4096),project_id:int|None=None):
    return validation_call(rig_editor.load,studio_store(),project_id,path)
@app.post("/api/rig-editor/save")
def rig_save(payload:RigEditorInput):
    return validation_call(rig_editor.save,studio_store(),payload.project_id,payload.source,payload.source_digest,payload.clip,payload.title,False)
@app.post("/api/rig-editor/submit",status_code=201)
def rig_submit(payload:RigEditorInput):
    return validation_call(rig_editor.save,studio_store(),payload.project_id,payload.source,payload.source_digest,payload.clip,payload.title,True)

import character_library as library
@app.get("/api/projects/{project_id}/library")
def character_library(project_id:int):
    return validation_call(library.catalog,studio_store(),coverage_project(project_id))
@app.post("/api/projects/{project_id}/library/styles",status_code=201)
def create_style(project_id:int,payload:library.StyleInput):
    return validation_call(library.create,studio_store(),coverage_project(project_id),"style",payload)
@app.post("/api/projects/{project_id}/library/characters",status_code=201)
def create_character(project_id:int,payload:library.CharacterInput):
    return validation_call(library.create,studio_store(),coverage_project(project_id),"character",payload)
@app.post("/api/projects/{project_id}/library/characters/{character_id}/pose-decision",status_code=201)
def decide_character_pose(project_id:int,character_id:str,payload:library.PoseDecision):
    return validation_call(library.pose_decision,studio_store(),coverage_project(project_id),character_id,payload)
@app.post("/api/projects/{project_id}/library/activate")
def activate_library(project_id:int,payload:library.Activate):
    return validation_call(library.activate,studio_store(),coverage_project(project_id),payload)

import art_direction
class StyleChoice(BaseModel):
    model_config=ConfigDict(extra="forbid")
    id:str=Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    revision:str=Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    digest:str=Field(pattern=r"^[0-9a-f]{64}$")
class DirectionSelection(BaseModel):
    model_config=ConfigDict(extra="forbid")
    style:StyleChoice|None

@app.get("/api/projects/{project_id}/image-art-direction")
def get_image_art_direction(project_id:int):
    project=coverage_project(project_id)
    store=studio_store()
    def get():
        with store.tx() as c:
            return art_direction.selection(c,store,project)
    return validation_call(get)

@app.post("/api/projects/{project_id}/image-art-direction")
def set_image_art_direction(project_id:int,payload:DirectionSelection):
    return validation_call(art_direction.select,studio_store(),coverage_project(project_id),
                           payload.style.model_dump() if payload.style else None)

import image_prompt_template
class ImageTemplateSettings(BaseModel):
    model_config=ConfigDict(extra="forbid")
    template:str=Field(min_length=1,max_length=4000)
    finish:Literal["project","clean_edges"]

@app.get("/api/projects/{project_id}/image-prompt-template")
def get_image_prompt_template(project_id:int):
    project=coverage_project(project_id)
    with studio_store().tx() as c:
        return image_prompt_template.read(c,project)

@app.post("/api/projects/{project_id}/image-prompt-template")
def save_image_prompt_template(project_id:int,payload:ImageTemplateSettings):
    return validation_call(image_prompt_template.save,studio_store(),coverage_project(project_id),
                           payload.template,payload.finish)

@app.get("/api/projects/{project_id}/image-art-direction/document")
def art_direction_document(project_id:int,path:str=Query(min_length=1,max_length=1024)):
    project=coverage_project(project_id)
    root=Path(project["root"]).resolve()
    candidate=(root/path).resolve()
    if not candidate.is_relative_to(root) or candidate.suffix.lower()!=".md" or not candidate.is_file():
        raise HTTPException(404,"Project Markdown document not found")
    if candidate.stat().st_size>16000:
        raise HTTPException(422,"Document is too large; paste the relevant guidelines instead")
    text=candidate.read_text(encoding="utf-8")
    if len(text)>4000:
        raise HTTPException(422,"Guidelines exceed 4000 characters; paste the relevant sections instead")
    return {"text":text,"path":str(candidate)}

import sprite_corrections

class SpritePreviewInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    path:str=Field(min_length=1,max_length=4096)
    digest:str=Field(pattern="^[0-9a-f]{64}$")
    overrides:dict[str,dict[str,dict[str,float]]]=Field(default_factory=dict)

class SpriteSaveInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    id:str=Field(pattern="^[0-9a-f]{32}$")

def correction_store(project_id):
    coverage_project(project_id)
    return studio_store()

@app.get("/api/projects/{project_id}/sprite-corrections/catalogs")
def correction_catalogs(project_id:int):
    return validation_call(sprite_corrections.catalogs,correction_store(project_id),project_id)

@app.get("/api/projects/{project_id}/sprite-corrections/profile")
def correction_profile(project_id:int,path:str=Query(max_length=4096)):
    return validation_call(sprite_corrections.load,correction_store(project_id),project_id,path)

@app.post("/api/projects/{project_id}/sprite-corrections/preview")
def correction_preview(project_id:int,payload:SpritePreviewInput):
    return validation_call(sprite_corrections.preview,correction_store(project_id),project_id,payload.path,payload.digest,payload.overrides)

@app.post("/api/projects/{project_id}/sprite-corrections/save")
def correction_save(project_id:int,payload:SpriteSaveInput):
    return validation_call(sprite_corrections.save,correction_store(project_id),project_id,payload.id)

@app.get("/api/projects/{project_id}/sprite-corrections/contact-sheet")
def correction_contact_sheet(project_id:int,id:str=Query(pattern="^[0-9a-f]{32}$")):
    path=validation_call(sprite_corrections.contact_sheet,correction_store(project_id),project_id,id)
    return FileResponse(path,media_type="image/png")

@app.get("/api/projects/{project_id}/sprite-corrections/motions")
def correction_motions(project_id:int,path:str=Query(max_length=4096)):
    return validation_call(sprite_corrections.motions,correction_store(project_id),project_id,path)

@app.get("/api/projects/{project_id}/sprite-corrections/motion-media")
def correction_motion_media(project_id:int,path:str=Query(max_length=4096),key:str=Query(max_length=100)):
    image=validation_call(sprite_corrections.motion_media,correction_store(project_id),project_id,path,key)
    return FileResponse(image,media_type="image/png")


if DIST.is_dir():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
