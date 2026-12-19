"""Immutable, project-scoped character and style revisions with pinned reference bytes."""
from __future__ import annotations
import hashlib,json,os,shutil,tempfile,subprocess
from pathlib import Path
from datetime import datetime,timezone
from typing import Literal
from pydantic import BaseModel,Field,ConfigDict,model_validator

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid")
class Registration(Strict):
    width:int=Field(ge=16,le=2048)
    height:int=Field(ge=16,le=2048)
    anchor_type:Literal["ground_contact","ground","pelvis","seat","prop"]="ground_contact"
    x:int=Field(ge=0)
    y:int=Field(ge=0)
    scale:float=Field(default=1,ge=.01,le=8)
    auto_fit:bool=False
    fps:int=Field(default=12,ge=1,le=30)
    columns:int=Field(default=8,ge=1,le=16)
    @model_validator(mode="after")
    def inside(self):
        if self.x>=self.width or self.y>=self.height:raise ValueError("Anchor outside registered cell")
        return self
class FileInput(Strict):
    path:str=Field(min_length=1,max_length=4096)
    sha256:str|None=Field(default=None,pattern=r"^[0-9a-f]{64}$")
class PaletteInput(FileInput):
    maturity:Literal["approved","reference_derived","provisional"]="provisional"
    note:str=Field(default="",max_length=1600)
class PoseInput(FileInput):
    id:str=Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    label:str=Field(min_length=1,max_length=160)
    direction:Literal["front","back","left","right","three-quarter","custom"]
    status:Literal["approved","provisional"]="provisional"
    evidence:str=Field(min_length=1,max_length=1800)
    registration:Registration
class Revision(Strict):
    id:str=Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    revision:str=Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    name:str=Field(min_length=1,max_length=160)
    authority:str=Field(min_length=1,max_length=1800)
    activate:bool=False
class StyleInput(Revision):
    reference:FileInput|None=None
    description:str=Field(min_length=1,max_length=4000)
    motion_standard:str=Field(default="",max_length=4000)
    transition_standard:str=Field(default="",max_length=4000)
    palette:PaletteInput|None=None
class CharacterInput(Revision):
    description:str=Field(default="",max_length=4000)
    identity_constraints:str=Field(default="",max_length=4000)
    mirroring:Literal["restricted","allowed","unknown"]="unknown"
    mirror_note:str=Field(default="",max_length=1800)
    style_id:str=Field(default="",max_length=80)
    style_revision:str=Field(default="",max_length=80)
    palette:PaletteInput|None=None
    poses:list[PoseInput]=Field(min_length=1,max_length=24)
    @model_validator(mode="after")
    def unique(self):
        if len({p.id for p in self.poses})!=len(self.poses):raise ValueError("Duplicate pose IDs")
        if bool(self.style_id)!=bool(self.style_revision):raise ValueError("Choose an exact style revision")
        return self
class Activate(Strict):
    kind:Literal["character","style"]
    id:str=Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    revision:str=Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    digest:str=Field(pattern=r"^[0-9a-f]{64}$")
    expected_current:str|None=None

def schema(c):
    c.execute("""CREATE TABLE IF NOT EXISTS library_revisions(
      project_root TEXT NOT NULL,kind TEXT NOT NULL,id TEXT NOT NULL,revision TEXT NOT NULL,
      definition TEXT NOT NULL,digest TEXT NOT NULL,created_at TEXT NOT NULL,
      PRIMARY KEY(project_root,kind,id,revision))""")
    c.execute("""CREATE TABLE IF NOT EXISTS library_current(
      project_root TEXT NOT NULL,kind TEXT NOT NULL,id TEXT NOT NULL,revision TEXT NOT NULL,
      PRIMARY KEY(project_root,kind,id))""")
def encode(v):return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def sha(p):
    h=hashlib.sha256()
    with Path(p).open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def read(c,root,kind,id,revision):
    schema(c);r=c.execute("SELECT * FROM library_revisions WHERE project_root=? AND kind=? AND id=? AND revision=?",(root,kind,id,revision)).fetchone()
    if not r:raise LookupError("Library revision not found")
    d=json.loads(r["definition"])
    if hashlib.sha256(encode(d).encode()).hexdigest()!=r["digest"]:raise ValueError("Library record integrity failed")
    return {**d,"digest":r["digest"],"created_at":r["created_at"]}
def current(c,root,kind,id):
    schema(c);r=c.execute("SELECT revision FROM library_current WHERE project_root=? AND kind=? AND id=?",(root,kind,id)).fetchone()
    return r[0] if r else None
def snapshot_root(store,project):
    return store.root/"outputs"/"character-library"/hashlib.sha256(project["root"].encode()).hexdigest()[:24]
def file_ok(store,project,f):
    try:
        p=Path(f["path"])
        return p.is_file() and p.stat().st_size<=50*1024**2 and not p.is_symlink() and p.resolve().is_relative_to(snapshot_root(store,project).resolve()) and sha(p)==f["sha256"]
    except (OSError,ValueError,KeyError):return False
def health(store,project,d):
    files=([d["palette"]] if d.get("palette") else [])+([d["reference"]] if d.get("reference") else [])+d.get("poses",[])
    return all(file_ok(store,project,f) for f in files)
def activate_record(c,store,project,d):
    if not health(store,project,d):raise ValueError("Library reference bytes changed")
    if d["kind"]=="character":
        if not any(p["status"]=="approved" for p in d["poses"]):raise ValueError("At least one explicitly approved pose is needed to activate a character revision")
        if d.get("style_id"):
            s=read(c,project["root"],"style",d["style_id"],d["style_revision"])
            if s["digest"]!=d["style_digest"] or not health(store,project,s):raise ValueError("Pinned style integrity failed")
    c.execute("""INSERT INTO library_current VALUES(?,?,?,?) ON CONFLICT(project_root,kind,id) DO UPDATE SET revision=excluded.revision""",(project["root"],d["kind"],d["id"],d["revision"]))
def activate(store,project,p):
    with store.tx() as c:
        d=read(c,project["root"],p.kind,p.id,p.revision)
        if d["digest"]!=p.digest or current(c,project["root"],p.kind,p.id)!=p.expected_current:raise ValueError("Library selection changed; refresh")
        activate_record(c,store,project,d)
    return {"activated":p.revision}

def create(store,project,kind,p,expected_current=None):
    from animation_editor import resolve_input,palette_info
    from studio_jobs import IMAGE
    if not p.name.strip() or not p.authority.strip():raise ValueError("Name and decision authority cannot be blank")
    d=p.model_dump(exclude={"activate"});d["kind"]=kind
    parent=snapshot_root(store,project)/kind/p.id;parent.mkdir(parents=True,exist_ok=True)
    final=parent/p.revision
    if not final.resolve().is_relative_to(snapshot_root(store,project).resolve()) or final.exists():raise ValueError("Revision already exists or unsafe path; create a new revision")
    # Validate and stage before acquiring the short database write transaction.
    if not parent.resolve().is_relative_to(snapshot_root(store,project).resolve()):raise ValueError("Unsafe library path")
    with tempfile.TemporaryDirectory(prefix=".library-",dir=parent) as temp:
        stage=Path(temp)/"revision";stage.mkdir();checks=[];total=0
        def copy(f,name,ext):
            nonlocal total
            src=resolve_input(store,project["id"],f["path"],ext)
            total+=src.stat().st_size
            if total>200*1024**2:raise ValueError("Reference revision exceeds 200 MiB")
            dest=stage/(name+src.suffix.lower());shutil.copyfile(src,dest);h=sha(dest)
            if (f.get("sha256") and h!=f["sha256"]) or sha(src)!=h:raise ValueError("Reference hash mismatch: "+src.name)
            f.update(path=str(final/dest.name),source_path=str(src),sha256=h)
            return dest
        if d.get("palette"):
            dest=copy(d["palette"],"palette",{".json"})
            info=palette_info(store,project["id"],str(dest))
            info["version"]=info["version"] or "palette-"+d["palette"]["sha256"][:12]
            d["palette"].update(info)
        if d.get("reference"):
            copy(d["reference"],"style-reference",IMAGE)
        for i,pose in enumerate(d.get("poses",[])):
            dest=copy(pose,"pose-"+str(i),IMAGE)
            checks.append({"path":str(dest),"registration":pose["registration"]})
        if checks:
            py=store.root/"tools/sprite-processor/.venv/bin/python"
            tool=store.root/"tools/game-animation/library_preflight.py"
            proc=subprocess.run([str(py),str(tool)],input=json.dumps(checks),capture_output=True,text=True,timeout=30)
            if proc.returncode:raise ValueError("Pose validation failed: "+proc.stdout[:500])
        digest=hashlib.sha256(encode(d).encode()).hexdigest()
        made=False
        try:
            with store.tx() as c:
                schema(c)
                if expected_current is not None and current(c,project["root"],kind,p.id)!=expected_current:
                    raise ValueError("Current character revision changed; refresh and try again")
                if final.exists() or c.execute("SELECT 1 FROM library_revisions WHERE project_root=? AND kind=? AND id=? AND revision=?",(project["root"],kind,p.id,p.revision)).fetchone():raise ValueError("Revision already exists")
                if kind=="character" and p.style_id:
                    style=read(c,project["root"],"style",p.style_id,p.style_revision)
                    if not health(store,project,style):raise ValueError("Style reference integrity failed")
                    # Pin the exact immutable style digest.
                    d["style_digest"]=style["digest"];digest=hashlib.sha256(encode(d).encode()).hexdigest()
                os.rename(stage,final);made=True
                c.execute("INSERT INTO library_revisions VALUES(?,?,?,?,?,?,?)",(project["root"],kind,p.id,p.revision,encode(d),digest,datetime.now(timezone.utc).isoformat()))
                if p.activate:activate_record(c,store,project,{**d,"digest":digest})
        except BaseException:
            if made:shutil.rmtree(final,ignore_errors=True)
            raise
    return {"id":p.id,"revision":p.revision,"digest":digest,"active":p.activate}

class PoseDecision(Strict):
    revision:str=Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    digest:str=Field(pattern=r"^[0-9a-f]{64}$")
    pose_id:str=Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    decision:Literal["approve","remove"]

def pose_decision(store,project,character_id,p):
    import re
    with store.tx() as c:
        if current(c,project["root"],"character",character_id)!=p.revision:
            raise ValueError("Only the current revision can be changed; refresh")
        d=read(c,project["root"],"character",character_id,p.revision)
        if d["digest"]!=p.digest or not health(store,project,d):
            raise ValueError("Character reference changed or failed integrity checks")
        versions=[r[0] for r in c.execute("SELECT revision FROM library_revisions WHERE project_root=? AND kind='character' AND id=?",(project["root"],character_id))]
    poses=[{k:v[k] for k in ("id","label","direction","status","evidence","registration","path","sha256")} for v in d["poses"]]
    target=next((v for v in poses if v["id"]==p.pose_id),None)
    if not target:raise ValueError("Pose not found")
    if p.decision=="approve":
        if target["status"]!="provisional":raise ValueError("Only provisional poses can be approved")
        target["status"]="approved"
        target["evidence"]+=" User approved this exact pose in the character library."
    else:
        poses.remove(target)
        if not any(v["status"]=="approved" for v in poses):
            raise ValueError("Keep at least one approved pose in the current revision")
    number=max([int(v[1:]) for v in versions if re.fullmatch(r"r[0-9]+",v)]+[0])+1
    payload={k:d.get(k,"") for k in ("id","name","description","identity_constraints","mirroring","mirror_note","style_id","style_revision")}
    palette=d.get("palette")
    payload.update(revision=f"r{number:03}",authority=f"User chose to {p.decision} pose {p.pose_id} from {p.revision}.",poses=poses,activate=True,
                   palette={k:palette[k] for k in ("path","sha256","maturity","note") if k in palette} if palette else None)
    return create(store,project,"character",CharacterInput(**payload),expected_current=p.revision)

def catalog(store,project):
    with store.tx() as c:
        schema(c)
        rows=[dict(r) for r in c.execute("SELECT * FROM library_revisions WHERE project_root=? ORDER BY kind,id,created_at DESC",(project["root"],))]
        active={(r["kind"],r["id"]):r["revision"] for r in c.execute("SELECT * FROM library_current WHERE project_root=?",(project["root"],))}
    result={"characters":[],"styles":[]}
    for r in rows:
        d=json.loads(r["definition"]);ok=hashlib.sha256(encode(d).encode()).hexdigest()==r["digest"] and health(store,project,d)
        result["characters" if r["kind"]=="character" else "styles"].append({**d,"digest":r["digest"],"created_at":r["created_at"],"active":active.get((r["kind"],r["id"]))==r["revision"],"healthy":ok})
    styles={(x["id"],x["revision"]):x for x in result["styles"]}
    for d in result["characters"]:
        if d.get("style_id"):
            style=styles.get((d["style_id"],d["style_revision"]))
            d["healthy"]=bool(d["healthy"] and style and style["healthy"] and style["digest"]==d.get("style_digest"))
    return result

def verify_spec(c,store,project,spec,base):
    link=spec.get("character_library")
    if not link:return
    if not project:raise ValueError("Character library selection requires a project")
    project=dict(project);root=project["root"]
    d=read(c,root,"character",link["id"],link["revision"])
    if current(c,root,"character",link["id"])!=d["revision"] or link["digest"]!=d["digest"] or spec["character"]!=d["id"] or not health(store,project,d):raise ValueError("Character revision changed or reference integrity failed; select again")
    poses={p["id"]:p for p in d["poses"] if p["status"]=="approved"}
    def match(value,ref):
        p=Path(value).expanduser()
        p=(base/p if not p.is_absolute() else p).resolve(strict=True)
        if not p.is_file() or p.stat().st_size>50*1024**2 or sha(p)!=ref["sha256"]:raise ValueError("Canonical input changed; detach or reselect library pose")
    start=poses.get(link["start_pose"])
    if not start:raise ValueError("Starting pose is not canonical")
    match(spec["starting_image"],start)
    if spec.get("orientation")!=start["direction"]:raise ValueError("Orientation differs from registered starting pose")
    if spec.get("end_image"):
        end=poses.get(link.get("end_pose"))
        if not end:raise ValueError("Ending pose is not canonical")
        match(spec["end_image"],end)
        if end["registration"]!=start["registration"]:raise ValueError("Start/end registrations differ; detach and configure explicitly")
    elif link.get("end_pose"):raise ValueError("Unexpected library end pose")
    if spec.get("previous_endpoint"):match(spec["previous_endpoint"],start)
    style=None
    if d.get("style_id"):
        style=read(c,root,"style",d["style_id"],d["style_revision"])
        if style["digest"]!=d["style_digest"] or not health(store,project,style):raise ValueError("Pinned style integrity failed")
    palette=d.get("palette") or (style or {}).get("palette")
    if not palette or palette["maturity"]=="provisional":raise ValueError("No usable non-provisional palette; detach or create a new revision")
    match(spec["palette"]["path"],palette)
    if spec["palette"]["version"]!=palette["version"]:raise ValueError("Palette version differs from library")
    for r in spec.get("character_references",[]):
        path=Path(r["path"]).expanduser();path=(base/path if not path.is_absolute() else path).resolve(strict=True)
        if not path.is_file() or path.stat().st_size>50*1024**2 or sha(path) not in {p["sha256"] for p in poses.values()}:raise ValueError("Additional reference is not an approved pose of this revision")
    # Geometry may be explicitly customized, but never describe it as canonical.
    return d
