"""Durable studio queue, typed inputs, immutable attempts and review decisions."""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ACTIVE = ("running", "cancel_requested")
TERMINAL = ("review", "approved", "rejected", "failed", "cancelled", "interrupted")
MEDIA = {".png",".jpg",".jpeg",".gif",".webp",".mp4",".webm",".wav",".mp3",".flac",".ogg"}
IMAGE = {".png",".jpg",".jpeg",".webp"}
REVIEW_NAMES = {"sheet_rgba.png","sheet_chroma.png","preview.gif","contact-sheet.png","first.png","last.png"}
def now(): return datetime.now(timezone.utc).isoformat()
def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()
def encode(value): return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def conflict(msg): raise HTTPException(409,msg)
def invalid(msg): raise HTTPException(422,msg)

class Params(BaseModel):
    model_config=ConfigDict(extra="forbid")
class Prompt(Params):
    prompt:str=Field(min_length=1,max_length=12000)
ImagePreset=Literal["flux3_base_q4","flux3_distilled_q4"]
ImageFinish=Literal["project","clean_edges"]

class ImageParams(Prompt):
    render_finish:ImageFinish|None=None
    preset:ImagePreset|None=None
    seed:int=Field(default=42,ge=0,le=2147483647)
    aspect:Literal["1:1s","9:16s","16:9s"]="1:1s"
    reference:str|None=Field(default=None,max_length=4096)
class VideoParams(Prompt):
    mode:Literal["t2v","i2v","keyframe"]="t2v"
    duration:float=Field(default=5,ge=1,le=15)
    width:int=Field(default=512,ge=256,le=768,multiple_of=32)
    height:int=Field(default=320,ge=256,le=768,multiple_of=32)
    quality:Literal["quick","balanced","standard","high"]="balanced"
    h3_quality:Literal["ultra_draft","fast_draft","draft","standard","high","best","fast_hd"]="draft"
    h3_length:Literal["3s","5s","10s","10s_dense","15s"]="3s"
    seed:int=Field(default=42,ge=0,le=2147483647)
    image:str|None=Field(default=None,max_length=4096)
    start_image:str|None=Field(default=None,max_length=4096)
    end_image:str|None=Field(default=None,max_length=4096)
    @model_validator(mode="after")
    def valid_images(self):
        if self.mode=="i2v" and not self.image: raise ValueError("Image-to-video requires an image")
        if self.mode=="keyframe" and not (self.start_image and self.end_image): raise ValueError("H3 requires both keyframes")
        if self.mode!="i2v" and self.image or self.mode!="keyframe" and (self.start_image or self.end_image): raise ValueError("Images must match the selected mode")
        return self
class MusicParams(Prompt):
    duration:float=Field(default=30,ge=5,le=120)
class SfxParams(Prompt):
    duration:float=Field(default=5,ge=.5,le=15)
class AnimationParams(Params):
    spec_path:str=Field(min_length=1,max_length=4096)
class RigParams(Params):
    clip_path:str=Field(min_length=1,max_length=4096)
TYPES={"rig":RigParams,"image":ImageParams,"video":VideoParams,"music":MusicParams,"sfx":SfxParams,"animation":AnimationParams}

class Submit(Params):
    title:str=Field(min_length=1,max_length=160)
    kind:Literal["image","video","animation","rig","music","sfx"]
    project_id:int|None=None
    params:dict
class Reorder(Params):
    ids:list[str]=Field(max_length=1000)
class Review(Params):
    decision:Literal["approve","reject"]
    artifact_digest:str=Field(pattern="^[0-9a-f]{64}$")
    notes:str=Field(default="",max_length=4000)
class Correction(Params):
    clip_path:str=Field(min_length=1,max_length=4096)

class ImageCorrection(Params):
    render_finish:ImageFinish|None=None
    preset:ImagePreset|None=None
    prompt:str=Field(min_length=1,max_length=12000)
    seed:int=Field(ge=0,le=2147483647)

class Resume(Params):
    reconciled:bool=False

class Store:
    def __init__(self,root,state):
        self.root=Path(root).resolve(); self.state=Path(state).resolve()
        self.outputs=self.root/"outputs"/"studio-jobs"
    @contextmanager
    def tx(self):
        self.state.mkdir(parents=True,exist_ok=True)
        c=sqlite3.connect(self.state/"studio.sqlite3",timeout=10,isolation_level=None)
        c.row_factory=sqlite3.Row
        try:
            c.execute("PRAGMA busy_timeout=10000")
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
            CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, root TEXT NOT NULL UNIQUE, asset_root TEXT, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS studio_jobs (
              id TEXT PRIMARY KEY, lineage TEXT NOT NULL, attempt INTEGER NOT NULL, parent_id TEXT,
              project_id INTEGER, project_name TEXT, title TEXT NOT NULL, kind TEXT NOT NULL, params TEXT NOT NULL,
              inputs TEXT NOT NULL, status TEXT NOT NULL, position INTEGER NOT NULL,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
              message TEXT NOT NULL DEFAULT '', artifacts TEXT, artifact_digest TEXT, qa_status TEXT,
              review_notes TEXT, reviewed_at TEXT, UNIQUE(lineage,attempt));
            CREATE TABLE IF NOT EXISTS studio_events (
              seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, at TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS studio_job_archives (job_id TEXT PRIMARY KEY, archived_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS studio_queue (id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL, hold TEXT NOT NULL, heartbeat TEXT, worker_message TEXT NOT NULL);
            INSERT OR IGNORE INTO studio_queue VALUES (1,1,'',NULL,'Worker not started');
            """)
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback(); raise
        finally: c.close()
    def event(self,c,j,event,detail=""):
        c.execute("INSERT INTO studio_events(job_id,at,event,detail) VALUES(?,?,?,?)",(j,now(),event,detail))
    def row(self,c,j):
        r=c.execute("SELECT * FROM studio_jobs WHERE id=?",(j,)).fetchone()
        if not r: raise HTTPException(404,"Job not found")
        return r
    def public(self,r):
        d=dict(r)
        for k in ("params","inputs","artifacts"):
            d[k]=json.loads(d[k]) if d[k] else None
        # Keep immutable local input paths out of the main list, but show names.
        d["inputs"]=[x["name"] for x in d["inputs"] or []]
        if d["artifacts"]:
            all_items=d["artifacts"]
            def rank(a):
                p=Path(a["path"]); n=p.name.lower()
                if p.suffix.lower() in {".gif",".mp4",".webm",".mp3",".wav",".flac",".ogg"}: return 0
                if n.startswith("candidate") or "sheet" in n or "first" in n or "last" in n: return 1
                return 2
            media=[a for a in all_items if Path(a["path"]).suffix.lower() in MEDIA]
            d["artifact_count"]=len(all_items)
            d["artifacts"]=sorted(media,key=lambda a:(rank(a),a["path"]))[:40]
        return d
    def get(self,j):
        with self.tx() as c: return self.public(self.row(c,j))
    def listing(self):
        with self.tx() as c:
            q=dict(c.execute("SELECT * FROM studio_queue WHERE id=1").fetchone())
            rows=c.execute("SELECT * FROM studio_jobs WHERE status IN ('queued','running','cancel_requested') ORDER BY CASE WHEN status='queued' THEN 1 ELSE 0 END, position,created_at").fetchall()
            rest=c.execute("SELECT * FROM studio_jobs WHERE status NOT IN ('queued','running','cancel_requested') AND id NOT IN (SELECT job_id FROM studio_job_archives) ORDER BY updated_at DESC LIMIT 200").fetchall()
            return {"queue":q,"jobs":[self.public(r) for r in [*rows,*rest]]}
    def archive_rejected(self):
        # Preserve records and files because approved descendants can reference them.
        with self.tx() as c:
            rows=c.execute("SELECT id FROM studio_jobs WHERE status='rejected' AND id NOT IN (SELECT job_id FROM studio_job_archives)").fetchall()
            t=now()
            for r in rows:
                c.execute("INSERT INTO studio_job_archives VALUES(?,?)",(r["id"],t))
                self.event(c,r["id"],"archived","Rejected attempt removed from current queues; files and lineage retained.")
            return {"archived":len(rows)}

    def archived(self):
        with self.tx() as c:
            rows=c.execute("SELECT j.*,a.archived_at FROM studio_jobs j JOIN studio_job_archives a ON a.job_id=j.id ORDER BY a.archived_at DESC,j.updated_at DESC").fetchall()
            return [self.public(r) for r in rows]

    def restore_archived(self,j):
        with self.tx() as c:
            self.row(c,j)
            cur=c.execute("DELETE FROM studio_job_archives WHERE job_id=?",(j,))
            if cur.rowcount: self.event(c,j,"restored","Rejected attempt returned to current queues.")
            return {"restored":bool(cur.rowcount)}

    def rig_reviews(self,project_id=None,status="review"):
        """Scope first; do not lose pending reviews behind generic history limits."""
        filters={"review":("review",),"approved":("approved",),"rejected":("rejected",),"superseded":("superseded",),"in_progress":("queued","running","cancel_requested")}
        if status not in (*filters,"all"):invalid("Invalid rig review filter")
        where="kind IN ('rig','rig_import') AND id NOT IN (SELECT job_id FROM studio_job_archives)"
        args=[]
        if project_id is not None:
            where+=" AND project_id=?";args.append(project_id)
        with self.tx() as c:
            q=dict(c.execute("SELECT * FROM studio_queue WHERE id=1").fetchone())
            raw={r["status"]:r["n"] for r in c.execute("SELECT status,COUNT(*) AS n FROM studio_jobs WHERE "+where+" GROUP BY status",args)}
            counts={k:sum(raw.get(v,0) for v in values) for k,values in filters.items()}
            counts["all"]=sum(raw.values())
            if status!="all":
                values=filters[status];where+=" AND status IN ("+",".join("?" for _ in values)+")";args.extend(values)
            rows=c.execute("SELECT * FROM studio_jobs WHERE "+where+" ORDER BY updated_at DESC,id DESC",args).fetchall()
            return {"queue":q,"jobs":[self.public(r) for r in rows],"counts":counts}
    def allowed_roots(self,c,project_id):
        roots=[(self.root/"outputs").resolve()]
        project=None
        if project_id is not None:
            project=c.execute("SELECT * FROM projects WHERE id=?",(project_id,)).fetchone()
            if not project: invalid("Project not registered")
            root=Path(project["root"]).resolve()
            if str(root)!=project["root"] or not root.is_dir(): invalid("Project root changed or missing")
            roots.append(root)
        return roots,project
    def snapshot(self,j,kind,params,roots,connection=None,project=None):
        folder=self.state/"job-inputs"/j
        folder.mkdir(parents=True,exist_ok=False)
        files=[]; copied={}
        def checked(value,base,ext,limit):
            p=Path(value).expanduser()
            p=(base/p if not p.is_absolute() else p).resolve(strict=True)
            if not any(p.is_relative_to(r) for r in roots):
                invalid("Reference is outside the selected project and studio outputs. Import it with Choose local image or select a project file.")
            if not p.is_file() or p.suffix.lower() not in ext:
                invalid("Input must be a supported file type")
            if p.stat().st_size>limit: invalid("Input file is too large")
            return p
        def copy(value,base,ext,limit=50*1024**2):
            p=checked(value,base,ext,limit)
            if p in copied:return copied[p]
            if len(files)>=64: invalid("Too many input files")
            dest=folder/f"{len(files):02d}{p.suffix.lower()}"
            shutil.copyfile(p,dest)
            files.append({"name":p.name,"path":str(dest),"sha256":sha(dest)})
            copied[p]=str(dest);return str(dest)
        try:
            for k in ("clip_path","spec_path","reference","image","start_image","end_image"):
                if params.get(k) and not Path(params[k]).expanduser().is_absolute():invalid("Use absolute input paths or ~/...")
            if kind=="rig":
                from rig_inputs import bundle,require_continuous_limbs
                clip,rig,clip_path,rig_path,dependencies=bundle(params["clip_path"],roots)
                require_continuous_limbs(rig)
                for part in rig["parts"]:part["image"]=copy(part["image"],rig_path.parent,IMAGE)
                rig["palette"]=copy(rig["palette"],rig_path.parent,{".json"},1024**2)
                rig["references"]=[copy(x,rig_path.parent,IMAGE) for x in rig["references"]]
                for k in ("previous_endpoint","expected_endpoint"):
                    if clip.get(k):clip[k]=copy(clip[k],clip_path.parent,IMAGE)
                for name,data in (("rig.json",rig),("clip.json",clip)):
                    dest=folder/name
                    if name=="clip.json":data["rig"]=str(folder/"rig.json")
                    dest.write_text(encode(data));files.append({"name":name,"path":str(dest),"sha256":sha(dest)})
                params["clip_path"]=str(folder/"clip.json")
            elif kind=="animation":
                spec_path=checked(params["spec_path"],Path.home(),{".json"},1024**2)
                spec=json.loads(spec_path.read_text())
                if not isinstance(spec,dict): invalid("Animation specification must be an object")
                from jsonschema import Draft202012Validator
                schema=json.loads((self.root/"tools/game-animation/animation.schema.json").read_text())
                errors=list(Draft202012Validator(schema).iter_errors(spec))
                if errors: invalid("Invalid animation spec: "+errors[0].message[:300])
                if spec.get("character_library"):
                    from character_library import verify_spec
                    if connection is None:invalid("Library provenance requires queue admission")
                    try:verify_spec(connection,self,project,spec,spec_path.parent)
                    except (ValueError,LookupError,OSError,TypeError) as exc:invalid("Invalid library provenance: "+str(exc)[:350])
                for k in ("starting_image","end_image","previous_endpoint"):
                    if spec.get(k): spec[k]=copy(spec[k],spec_path.parent,IMAGE)
                spec["palette"]["path"]=copy(spec["palette"]["path"],spec_path.parent,{".json"},1024**2)
                for ref in spec.get("character_references",[]): ref["path"]=copy(ref["path"],spec_path.parent,IMAGE)
                out=spec["output_requirements"]
                if out.get("handoff",{}).get("previous_endpoint"): out["handoff"]["previous_endpoint"]=copy(out["handoff"]["previous_endpoint"],spec_path.parent,IMAGE)
                # QA and matte overrides must remain numeric/configuration-only, not arbitrary file paths.
                def reject_paths(obj):
                    if isinstance(obj,dict):
                        for k,v in obj.items():
                            if isinstance(v,str) and any(x in k.lower() for x in ("path","file","endpoint","reference")): invalid("File references in QA/matte overrides are not supported")
                            reject_paths(v)
                    elif isinstance(obj,list):
                        for v in obj:reject_paths(v)
                reject_paths(out.get("qa",{}));reject_paths(out.get("matte",{}))
                dest=folder/"animation.json";dest.write_text(encode(spec))
                files.append({"name":spec_path.name,"path":str(dest),"sha256":sha(dest)})
                params["spec_path"]=str(dest)
            else:
                for k in ("reference","image","start_image","end_image"):
                    if params.get(k):params[k]=copy(params[k],Path.home(),IMAGE)
            return params,files
        except (OSError,ValueError,KeyError,TypeError) as e:
            shutil.rmtree(folder,ignore_errors=True); invalid("Cannot snapshot inputs: "+str(e)[:250])
        except BaseException:
            shutil.rmtree(folder,ignore_errors=True);raise
    def next_position(self,c):
        return c.execute("SELECT COALESCE(MAX(position),0)+1 FROM studio_jobs WHERE status='queued'").fetchone()[0]
    def submit(self,p,correction_of=None):
        try: params=TYPES[p.kind].model_validate(p.params).model_dump()
        except ValidationError as e: invalid(str(e)[:700])
        if not p.title.strip() or ("prompt" in params and not params["prompt"].strip()):invalid("Title and prompt cannot be blank")
        j=uuid.uuid4().hex
        with self.tx() as c:
            roots,project=self.allowed_roots(c,p.project_id)
            if p.kind=="animation" and p.project_id is not None:
                from pipeline_settings import read
                try:rigged=read(self.root,self.state,p.project_id)["rigged_animation_enabled"]
                except LookupError:rigged=False
                except (OSError,ValueError):conflict("Project animation policy unavailable; reload settings")
                if rigged:conflict("Project uses rigged character animation; author a rigged candidate instead of submitting video animation")
            if c.execute("SELECT COUNT(*) FROM studio_jobs WHERE status='queued'").fetchone()[0]>=1000:conflict("Queue is full")
            parent=None
            if correction_of:
                parent=self.row(c,correction_of)
                if p.kind!="animation" or parent["kind"]!="animation" or parent["status"]!="rejected" or parent["project_id"]!=p.project_id:
                    conflict("Select a rejected animation in the same project")
                if c.execute("SELECT 1 FROM studio_jobs WHERE lineage=? AND attempt>?",(parent["lineage"],parent["attempt"])).fetchone():
                    conflict("A newer attempt exists")
            params,inputs=self.snapshot(j,p.kind,params,roots,c,project)
            if p.kind=="image":
                import art_direction
                try: art_direction.attach(self,c,project,params,inputs,j)
                except (ValueError,LookupError,OSError) as exc:
                    shutil.rmtree(self.state/"job-inputs"/j,ignore_errors=True)
                    invalid("Art direction unavailable: "+str(exc)[:300])
                params["preset"]=params.get("preset") or ("flux3_base_q4" if params.get("art_direction") else "flux3_distilled_q4")
                import image_prompt_template
                image_prompt_template.attach(c,project,params)
            t=now()
            c.execute("""INSERT INTO studio_jobs(id,lineage,attempt,parent_id,project_id,project_name,title,kind,params,inputs,status,position,created_at,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?,'queued',?,?,?)""",(j,parent["lineage"] if parent else j,parent["attempt"]+1 if parent else 1,correction_of,p.project_id,project["name"] if project else None,p.title.strip(),p.kind,encode(params),encode(inputs),self.next_position(c),t,t))
            self.event(c,j,"correction_submitted" if parent else "submitted",parent["review_notes"] or "" if parent else "")
            return self.public(self.row(c,j))
    def reorder(self,ids):
        with self.tx() as c:
            current=[r[0] for r in c.execute("SELECT id FROM studio_jobs WHERE status='queued' ORDER BY position")]
            if len(ids)!=len(current) or set(ids)!=set(current):conflict("Queue changed; refresh and try again")
            for i,j in enumerate(ids,1):c.execute("UPDATE studio_jobs SET position=?,updated_at=? WHERE id=?",(i,now(),j))
            self.event(c,None,"reordered",encode(ids))
        return self.listing()
    def pause(self):
        with self.tx() as c:
            c.execute("UPDATE studio_queue SET paused=1 WHERE id=1")
            self.event(c,None,"paused")
        return self.listing()
    def resume(self,reconciled=False):
        with self.tx() as c:
            q=c.execute("SELECT hold FROM studio_queue WHERE id=1").fetchone()
            if q["hold"] and not reconciled:conflict("Recovery hold: verify previous processes and providers are idle before acknowledging")
            c.execute("UPDATE studio_queue SET paused=0,hold='' WHERE id=1")
            self.event(c,None,"resumed","Manual recovery acknowledgment" if reconciled else "")
        return self.listing()
    def cancel(self,j):
        with self.tx() as c:
            r=self.row(c,j)
            if r["status"]=="cancel_requested":return self.public(r)
            if r["status"] not in ("queued","running"):conflict("Only queued or running attempts can be cancelled")
            queued=r["status"]=="queued"
            c.execute("UPDATE studio_jobs SET status=?,message=?,updated_at=?,finished_at=? WHERE id=?",("cancelled" if queued else "cancel_requested","Cancelled before execution" if queued else "Waiting for engine to stop or drain",now(),now() if queued else None,j))
            self.event(c,j,"cancelled" if queued else "cancel_requested")
            return self.public(self.row(c,j))
    def corrections(self):
        with self.tx() as c:
            rows=c.execute("""SELECT r.* FROM studio_jobs r WHERE r.kind='rig' AND r.status='rejected'
                AND r.id NOT IN (SELECT job_id FROM studio_job_archives)
                AND NOT EXISTS (SELECT 1 FROM studio_jobs n WHERE n.lineage=r.lineage AND n.attempt>r.attempt)
                ORDER BY r.reviewed_at,r.id""").fetchall()
            return [self.public(r) for r in rows]
    def correct(self,j,p):
        with self.tx() as c:
            r=self.row(c,j)
            if r["kind"]!="rig" or r["status"]!="rejected":conflict("Select a rejected rig")
            if c.execute("SELECT 1 FROM studio_jobs WHERE lineage=? AND attempt>?",(r["lineage"],r["attempt"])).fetchone():conflict("A newer attempt exists")
            roots,project=self.allowed_roots(c,r["project_id"])
            new=uuid.uuid4().hex
            params,inputs=self.snapshot(new,"rig",{"clip_path":p.clip_path},roots,c,project)
            try:
                # Normalize snapshot-local paths before comparing content.
                def signature(items):
                    paths={x["path"]:x["name"] for x in items}
                    def normalize(v):
                        if isinstance(v,dict):return {k:normalize(x) for k,x in v.items()}
                        if isinstance(v,list):return [normalize(x) for x in v]
                        return paths.get(v,v) if isinstance(v,str) else v
                    return sorted((x["name"],encode(normalize(json.loads(Path(x["path"]).read_text()))) if x["name"] in ("rig.json","clip.json") else x["sha256"]) for x in items)
                if signature(inputs)==signature(json.loads(r["inputs"])):conflict("Correction must change rig or motion inputs")
                t=now()
                c.execute("""INSERT INTO studio_jobs(id,lineage,attempt,parent_id,project_id,project_name,title,kind,params,inputs,status,position,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,'queued',?,?,?)""",(new,r["lineage"],r["attempt"]+1,j,r["project_id"],r["project_name"],r["title"],"rig",encode(params),encode(inputs),self.next_position(c),t,t))
                self.event(c,new,"correction_submitted",r["review_notes"] or "")
                return self.public(self.row(c,new))
            except BaseException:
                shutil.rmtree(self.state/"job-inputs"/new,ignore_errors=True)
                raise
    def wizard_images(self,project_id=None):
        with self.tx() as c:
            rows=c.execute("""SELECT * FROM studio_jobs WHERE kind IN ('image','video','rig','animation')
                AND status IN ('review','approved','rejected','queued','running','failed','interrupted')
                AND id NOT IN (SELECT job_id FROM studio_job_archives)
                AND (? IS NULL OR project_id=? OR project_id IS NULL)
                ORDER BY updated_at DESC LIMIT 200""",(project_id,project_id)).fetchall()
            return [self.public(r) for r in rows]

    def correct_image(self,j,p):
        if not p.prompt.strip():invalid("Prompt cannot be blank")
        with self.tx() as c:
            r=self.row(c,j)
            if r["kind"] not in ("image","video") or r["status"]!="rejected":conflict("Select a rejected image or video")
            if c.execute("SELECT 1 FROM studio_jobs WHERE lineage=? AND attempt>?",(r["lineage"],r["attempt"])).fetchone():conflict("A newer attempt exists")
            if c.execute("SELECT COUNT(*) FROM studio_jobs WHERE status='queued'").fetchone()[0]>=1000:conflict("Queue is full")
            params=json.loads(r["params"])
            roots,project=self.allowed_roots(c,r["project_id"])
            inputs=json.loads(r["inputs"])
            input_root=(self.state/"job-inputs").resolve()
            lineage_ids={x[0] for x in c.execute("SELECT id FROM studio_jobs WHERE lineage=?",(r["lineage"],))}
            snapshot_folders=set()
            for key in ("reference","image","start_image","end_image"):
                value=params.get(key)
                if not value:continue
                match=next((x for x in inputs if x["path"]==value),None)
                path=Path(value)
                resolved=path.resolve()
                folder=resolved.parent
                if (not match or path.is_symlink() or resolved!=path or folder.parent!=input_root
                    or folder.name not in lineage_ids or not path.is_file() or sha(path)!=match["sha256"]):
                    conflict("Original reference snapshot is missing or changed")
                snapshot_folders.add(folder)
            roots=[*roots,*snapshot_folders]
            params.pop("art_direction",None)
            params.pop("prompt_template",None)
            prompt=p.prompt.strip()
            seed=p.seed
            if r["kind"]=="image":
                import art_direction
                import secrets
                direction=art_direction.selection(c,self,project)
                prompt=art_direction.clean_image_correction(prompt,direction)
                if not prompt:invalid("Prompt cannot be blank after removing previous corrections")
                if seed==params.get("seed"):
                    seed=(seed+1+secrets.randbelow(2147483647)) % 2147483648
            params.update(prompt=prompt,seed=seed)
            new=uuid.uuid4().hex
            params,inputs=self.snapshot(new,r["kind"],params,roots,c,project)
            if r["kind"]=="image":
                import art_direction
                try: art_direction.attach(self,c,project,params,inputs,new)
                except (ValueError,LookupError,OSError) as exc:
                    shutil.rmtree(self.state/"job-inputs"/new,ignore_errors=True)
                    invalid("Art direction unavailable: "+str(exc)[:300])
                params["preset"]=p.preset or ("flux3_base_q4" if params.get("art_direction") else params.get("preset") or "flux3_distilled_q4")
                params["render_finish"]=p.render_finish or params.get("render_finish")
                import image_prompt_template
                image_prompt_template.attach(c,project,params)
            t=now()
            c.execute("""INSERT INTO studio_jobs(id,lineage,attempt,parent_id,project_id,project_name,title,kind,params,inputs,status,position,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,'queued',?,?,?)""",(new,r["lineage"],r["attempt"]+1,j,r["project_id"],r["project_name"],r["title"],r["kind"],encode(params),encode(inputs),self.next_position(c),t,t))
            self.event(c,new,"image_correction_submitted",r["review_notes"] or "")
            return self.public(self.row(c,new))

    def animation_correction_draft(self,j):
        with self.tx() as c:
            r=self.row(c,j)
            if r["kind"]!="animation" or r["status"]!="rejected":conflict("Select a rejected registered animation")
            inputs=json.loads(r["inputs"])
            folder=(self.state/"job-inputs"/j).resolve()
            for item in inputs:
                p=Path(item["path"])
                if p.is_symlink() or p.resolve().parent!=folder or not p.is_file() or sha(p)!=item["sha256"]:
                    conflict("Animation input snapshot is missing or changed")
            spec_path=Path(json.loads(r["params"])["spec_path"])
            if not any(x["path"]==str(spec_path) for x in inputs):conflict("Animation specification is missing")
            spec=json.loads(spec_path.read_text())
            dest=self.root/"outputs"/"wizard-drafts"/uuid.uuid4().hex
            dest.mkdir(parents=True,exist_ok=False)
            try:
                mapping={}
                for item in inputs:
                    source=Path(item["path"])
                    if source==spec_path:continue
                    target=dest/source.name
                    shutil.copyfile(source,target)
                    mapping[str(source)]=str(target)
                def relocate(value):
                    if isinstance(value,dict):return {k:relocate(v) for k,v in value.items()}
                    if isinstance(value,list):return [relocate(v) for v in value]
                    return mapping.get(value,value) if isinstance(value,str) else value
                return {"spec":relocate(spec),"project_id":r["project_id"],"title":r["title"],"notes":r["review_notes"] or ""}
            except BaseException:
                shutil.rmtree(dest,ignore_errors=True);raise

    def approved_image(self,j):
        with self.tx() as c:
            r=self.row(c,j)
            if r["kind"]!="image" or r["status"]!="approved":conflict("Approve the image before choosing a motion route")
            items,digest=self.inventory(j)
            if digest!=r["artifact_digest"]:conflict("Approved image files changed")
            item=next((x for x in items if x["path"]=="candidate.png"),None)
            if not item:conflict("Approved candidate PNG is missing")
            return {"path":str(self.output_dir(j)/item["path"]),"sha256":item["sha256"],"project_id":r["project_id"],"title":r["title"]}

    def retry(self,j):
        with self.tx() as c:
            r=self.row(c,j)
            if r["kind"]=="rig" and r["status"]=="rejected":conflict("Author a correction and submit it through the correction queue")
            if r["kind"]=="rig_import":conflict("Imported atlas is read-only; author a new rig revision instead")
            if r["status"] not in ("failed","cancelled","rejected","interrupted","blocked"):conflict("Only failed, cancelled, rejected or interrupted attempts may be retried")
            if c.execute("SELECT 1 FROM studio_jobs WHERE lineage=? AND status IN ('queued','running','cancel_requested','review')",(r["lineage"],)).fetchone():conflict("An active attempt already exists")
            if c.execute("SELECT MAX(attempt) FROM studio_jobs WHERE lineage=?",(r["lineage"],)).fetchone()[0]!=r["attempt"]:conflict("Retry the latest attempt")
            new=uuid.uuid4().hex;t=now()
            c.execute("""INSERT INTO studio_jobs(id,lineage,attempt,parent_id,project_id,project_name,title,kind,params,inputs,status,position,created_at,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?,'queued',?,?,?)""",(new,r["lineage"],r["attempt"]+1,j,r["project_id"],r["project_name"],r["title"],r["kind"],r["params"],r["inputs"],self.next_position(c),t,t))
            self.event(c,new,"retried",j)
            return self.public(self.row(c,new))
    def output_dir(self,j):return self.outputs/j
    def inventory(self,j):
        folder=self.output_dir(j)
        items=[]
        for p in sorted(folder.rglob("*")):
            if p.is_symlink():raise ValueError("Unexpected output symlink")
            if p.is_file() and p.suffix.lower() in MEDIA|{".json"}:
                rel=str(p.relative_to(folder))
                items.append({"path":rel,"sha256":sha(p),"bytes":p.stat().st_size})
        return items,hashlib.sha256(encode(items).encode()).hexdigest()
    def review(self,j,p):
        # Hash the actual current artifact bundle before changing its review state.
        with self.tx() as c:
            r=self.row(c,j)
            if r["status"]!="review":conflict("Only completed candidates awaiting review can be reviewed")
            if not r["artifact_digest"] or r["artifact_digest"]!=p.artifact_digest:conflict("Candidate revision changed; refresh")
            if p.decision=="approve" and r["qa_status"] in ("FAIL","REVIEW_REQUIRED","BLOCKED"):conflict("Technical QC blocks approval; reject and retry")
            try: _,digest=self.inventory(j)
            except (OSError,ValueError):conflict("Candidate files unavailable or changed")
            if digest!=r["artifact_digest"]:conflict("Candidate files changed since completion; cannot review")
            t=now(); status="approved" if p.decision=="approve" else "rejected"
            c.execute("UPDATE studio_jobs SET status=?,review_notes=?,reviewed_at=?,updated_at=? WHERE id=?",(status,p.notes,t,t,j))
            self.event(c,j,status,p.notes)
            return self.public(self.row(c,j))
    def events(self,j):
        with self.tx() as c:
            self.row(c,j)
            return [dict(r) for r in c.execute("SELECT * FROM studio_events WHERE job_id=? ORDER BY seq",(j,))]
    def heartbeat(self,msg):
        with self.tx() as c:c.execute("UPDATE studio_queue SET heartbeat=?,worker_message=? WHERE id=1",(now(),msg[:500]))
    def recover(self):
        with self.tx() as c:
            rows=c.execute("SELECT id FROM studio_jobs WHERE status IN ('running','cancel_requested')").fetchall()
            if rows:
                msg="Previous worker exited during execution; inspect provider jobs and artifacts before resuming."
                c.execute("UPDATE studio_queue SET paused=1,hold=? WHERE id=1",(msg,))
                for r in rows:
                    c.execute("UPDATE studio_jobs SET status='interrupted',message=?,updated_at=?,finished_at=? WHERE id=?",(msg,now(),now(),r["id"]))
                    self.event(c,r["id"],"interrupted",msg)
    def peek(self):
        with self.tx() as c:
            if c.execute("SELECT paused OR hold!='' FROM studio_queue WHERE id=1").fetchone()[0]:return None
            return c.execute("SELECT * FROM studio_jobs WHERE status='queued' ORDER BY position,created_at LIMIT 1").fetchone()
    def claim(self,j):
        with self.tx() as c:
            if c.execute("SELECT paused OR hold!='' FROM studio_queue WHERE id=1").fetchone()[0]:return None
            if c.execute("SELECT 1 FROM studio_jobs WHERE status IN ('running','cancel_requested')").fetchone():return None
            head=c.execute("SELECT id FROM studio_jobs WHERE status='queued' ORDER BY position,created_at LIMIT 1").fetchone()
            if not head or head[0]!=j:return None
            kind=self.row(c,j)["kind"]
            if kind in ("music","sfx") and c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='engine_preferences'").fetchone():
                pref=c.execute("SELECT enabled FROM engine_preferences WHERE engine=?",(kind,)).fetchone()
                if pref and not pref[0]:return None
            t=now();c.execute("UPDATE studio_jobs SET status='running',started_at=?,updated_at=?,message='' WHERE id=?",(t,t,j))
            self.event(c,j,"started");return self.row(c,j)
    def finish(self,j,status,message,artifacts=None,digest=None,qa=None,hold=False):
        with self.tx() as c:
            r=self.row(c,j)
            if r["status"] not in ACTIVE:return
            if status=="review" and r["status"]=="cancel_requested":status="cancelled";message="Cancellation requested; completed output retained but not eligible for approval"
            t=now()
            c.execute("UPDATE studio_jobs SET status=?,message=?,artifacts=?,artifact_digest=?,qa_status=?,updated_at=?,finished_at=? WHERE id=?",(status,message,encode(artifacts) if artifacts else None,digest,qa,t,t,j))
            if hold:c.execute("UPDATE studio_queue SET paused=1,hold=? WHERE id=1",(message,))
            self.event(c,j,status,message)
