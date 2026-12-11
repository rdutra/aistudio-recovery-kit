"""Project-scoped coverage requirements and read-only evidence reconciliation."""
from __future__ import annotations
import hashlib,json,re,subprocess,sys
from pathlib import Path
from datetime import datetime,timezone
from pydantic import BaseModel,Field,ConfigDict
from typing import Literal
from external_queues import entries

class Probe(BaseModel):
    model_config=ConfigDict(extra="forbid")
    path:str=Field(max_length=1000)
    contains:str=Field(min_length=1,max_length=500)
class Requirement(BaseModel):
    model_config=ConfigDict(extra="forbid")
    id:str=Field(pattern=r"^[a-zA-Z0-9_-]{1,160}$")
    title:str=Field(min_length=1,max_length=160)
    character:str=Field(default="",max_length=100)
    scene:str=Field(default="",max_length=150)
    priority:Literal["P0","P1","P2","P3"]="P1"
    disposition:Literal["required","optional","deferred","obsolete","unassessed"]="required"
    note:str=Field(default="",max_length=2000)
    source:str=Field(default="",max_length=80)
    job_id:str=Field(default="",max_length=200)
    studio_lineage:str=Field(default="",max_length=200)
    manifests:list[str]=Field(default_factory=list,max_length=30)
    probes:list[Probe]=Field(default_factory=list,max_length=30)

def schema(c):
    c.execute("""CREATE TABLE IF NOT EXISTS coverage_requirements(
        project_root TEXT NOT NULL,id TEXT NOT NULL,definition TEXT NOT NULL,
        playtest_digest TEXT,playtest_note TEXT,playtested_at TEXT,
        PRIMARY KEY(project_root,id))""")
def upsert(c,project,requirement):
    schema(c)
    key=project["root"];data=requirement.model_dump_json()
    # Keep playtest evidence only if the definition remains unchanged.
    c.execute("""INSERT INTO coverage_requirements(project_root,id,definition) VALUES(?,?,?)
    ON CONFLICT(project_root,id) DO UPDATE SET
    playtest_digest=CASE WHEN definition=excluded.definition THEN playtest_digest END,
    playtest_note=CASE WHEN definition=excluded.definition THEN playtest_note END,
    playtested_at=CASE WHEN definition=excluded.definition THEN playtested_at END,
    definition=excluded.definition""",(key,requirement.id,data))
def scoped(root,value):
    p=Path(value)
    if p.is_absolute() or ".." in p.parts:raise ValueError("Paths must be project-relative")
    p=(root/p).resolve()
    if not p.is_relative_to(root):raise ValueError("Path outside project")
    return p
def digest(p,limit=128*1024*1024):
    if p.stat().st_size>limit:raise ValueError("Evidence file exceeds limit")
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def source_evidence(state,project):
    sources={};warnings=[]
    try:configured=entries(state)
    except (OSError,ValueError):return {},["Production configuration unavailable"]
    for e in configured:
        if e.get("project_id")!=project["id"] or e.get("coverage_project_root")!=project["root"] or not e.get("coverage_adapter"):continue
        try:
            p=(Path(state)/"adapters"/e["coverage_adapter"]).resolve(strict=True)
            if not p.is_relative_to(Path(state).resolve()/"adapters") or p.suffix!=".py":raise ValueError("Invalid adapter")
            r=subprocess.run([sys.executable,str(p)],input=json.dumps({"project_root":project["root"]}).encode(),capture_output=True,timeout=20,check=True)
            if len(r.stdout)>2*1024*1024:raise ValueError("Oversize adapter response")
            d=json.loads(r.stdout)
            if not isinstance(d.get("jobs"),dict) or len(d["jobs"])>2000:raise ValueError("Invalid source evidence")
            sources[e["id"]]=d["jobs"]
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):warnings.append("Coverage source unavailable: "+e["id"])
    return sources,warnings

def inspect(root,req,source,queue,record):
    root=Path(root).resolve()
    files=[];probes=[];hashes=[];review_hashes=set();bad=False
    for path in req.manifests:
        item={"path":path,"present":False,"integrity":"unknown","review_hash":"","frames":None}
        try:
            p=scoped(root,path)
            if p.is_file():
                item["present"]=True
                if p.stat().st_size>2*1024*1024:raise ValueError("Oversize manifest")
                m=json.loads(p.read_text());a=m.get("animation",m)
                n=a.get("frame_count");item["frames"]=n if type(n)==int else None
                item["technical_status"]=str(m.get("technical_status") or a.get("review_status") or "")[:300]
                atlas=scoped(root,str((p.parent/"sheet_rgba.png").relative_to(root)))
                if not atlas.is_file() or type(n)!=int or n<2:raise ValueError("Missing atlas or multi-frame animation")
                actual=digest(atlas);expected=m.get("source_atlas_sha256") or a.get("file_sha256",{}).get("sheet_rgba.png")
                item["integrity"]="verified" if expected==actual else "mismatch" if expected else "unverified"
                if item["integrity"]=="mismatch":bad=True
                for key in ("owner_review","source_review","review"):
                    review=m.get(key)
                    if isinstance(review,dict) and review.get("manifest_sha256"):
                        item["review_hash"]=review["manifest_sha256"];review_hashes.add(item["review_hash"]);break
                hashes.append((path,digest(p),actual))
        except (ValueError,OSError,TypeError,KeyError):item["integrity"]="invalid";bad=True
        files.append(item)
    for p in req.probes:
        hit=False;line=None
        try:
            f=scoped(root,p.path)
            if f.is_file() and f.stat().st_size<=2*1024*1024:
                txt=f.read_text();pos=txt.find(p.contains);hit=pos>=0
                if hit:line=txt[:pos].count("\n")+1
                hashes.append((p.path,digest(f)))
        except (ValueError,OSError,UnicodeError):pass
        probes.append({"path":p.path,"contains":p.contains,"matched":hit,"line":line})
    installed=bool(files) and all(f["present"] and f["integrity"] in ("verified","unverified") for f in files)
    binding="matched" if probes and all(p["matched"] for p in probes) else "not_matched" if probes else "unknown"
    source_status=str(source.get("status") or "unknown");owner=str(source.get("decision") or "unknown")
    current=source.get("review_hash")
    provenance="unknown"
    if review_hashes and current:
        provenance="current" if installed and all(f["review_hash"]==current for f in files) else "different_revision" if any(h!=current for h in review_hashes) else "partial_current"
        if owner=="VISUAL_REJECTED" and current in review_hashes:provenance="rejected_revision"
    elif installed and review_hashes:provenance="historical_only"
    active=[j for j in queue if j["status"] in ("queued","running","cancel_requested")]
    digest_value=hashlib.sha256(json.dumps([req.model_dump(),hashes,source_status,owner,current],sort_keys=True).encode()).hexdigest()
    tested=bool(record.get("playtest_digest")==digest_value and installed and binding=="matched" and not bad and provenance not in ("different_revision","rejected_revision"))
    if req.disposition in ("obsolete","deferred"):status=req.disposition
    elif bad:status="invalid_evidence"
    elif provenance in ("different_revision","rejected_revision"):status="revision_conflict"
    elif installed and binding=="matched":status="playtested" if tested else "binding_evidence"
    elif installed:status="installed_unbound"
    elif active:status="in_progress"
    elif req.manifests and (source_status.startswith("OWNER_APPROVED") or owner=="VISUAL_APPROVED"):status="approved_not_installed"
    elif req.manifests:status="missing"
    else:status="unmapped"
    flags=[]
    if len(active)>1:flags.append("Multiple live attempts for the same requirement")
    if active and req.disposition in ("obsolete","deferred"):flags.append("Queued despite obsolete/deferred requirement")
    if active and installed and binding=="matched" and provenance=="current":flags.append("Potential redundant generation; inspect correction intent")
    if req.disposition=="required" and not installed and not active:flags.append("Required coverage not installed or queued")
    if provenance in ("different_revision","rejected_revision"):flags.append("Installed provenance conflicts with latest source decision")
    return {**req.model_dump(),"status":status,"installed":installed,"binding":binding,"provenance":provenance,"source_status":source_status,"source_owner":owner,"queue":[{"id":j["id"],"title":j["title"],"status":j["status"]} for j in active],"files":files,"binding_evidence":probes,"flags":flags,"digest":digest_value,"playtested":tested,"playtest_note":record.get("playtest_note") or "","playtested_at":record.get("playtested_at"),"playtest_stale":bool(record.get("playtest_digest") and not tested)}

def report(store,project):
    root=Path(project["root"]).resolve()
    with store.tx() as c:
        schema(c);records=[dict(r) for r in c.execute("SELECT * FROM coverage_requirements WHERE project_root=? ORDER BY id",(project["root"],))]
        q=[dict(r) for r in c.execute("SELECT id,title,status,kind,params,lineage,updated_at FROM studio_jobs WHERE project_id=?",(project["id"],))]
    sources,warnings=source_evidence(store.state,project)
    from character_library import catalog
    try:
        characters={v["id"]:{"id":v["id"],"name":v["name"],"revision":v["revision"],"healthy":v["healthy"],"approved_poses":sum(p["status"]=="approved" for p in v["poses"]),"style_id":v["style_id"],"style_revision":v["style_revision"]} for v in catalog(store,project)["characters"] if v["active"]}
    except (ValueError,OSError,KeyError,TypeError):
        characters={};warnings.append("Character library evidence unavailable")
    lookup={};direct={}
    for j in q:
        p=json.loads(j["params"])
        if j["kind"]=="production" and j["status"] in ("queued","running","cancel_requested"):lookup.setdefault((p.get("source"),p.get("job_id")),[]).append(j)
        elif j["kind"]!="production":direct.setdefault(j["lineage"],[]).append(j)
    rows=[]
    for r in records:
        req=Requirement.model_validate_json(r["definition"])
        source=sources.get(req.source,{}).get(req.job_id,{})
        live=lookup.get((req.source,req.job_id),[])
        if req.studio_lineage and not req.source:
            attempts=direct.get(req.studio_lineage,[])
            live=attempts
            if attempts:
                latest=max(attempts,key=lambda x:x["updated_at"]);source={"status":latest["status"],"decision":"VISUAL_APPROVED" if latest["status"]=="approved" else "unknown"}
        row=inspect(root,req,source,live,r)
        row["library_character"]=characters.get(req.character)
        rows.append(row)
    tracked={(r["source"],r["job_id"]) for r in rows if r["source"] and r["job_id"]}
    for source in sorted({s for s,j in tracked if s not in sources}):
        if not any(source in w for w in warnings):warnings.append("No coverage evidence from source: "+source)
    unmapped=[{"source":s,"job_id":j,"status":v.get("status","unknown")} for s,items in sources.items() for j,v in items.items() if (s,j) not in tracked and v.get("kind")=="animation"]
    links={}
    for r in rows:
        if r["source"] and r["job_id"]:links.setdefault((r["source"],r["job_id"]),[]).append(r)
        elif r["studio_lineage"]:links.setdefault(("direct",r["studio_lineage"]),[]).append(r)
    for linked in links.values():
        if len(linked)>1:
            for r in linked:r["flags"].append("Multiple requirements share this generation identity; confirm intentional reuse")
    counts={}
    for r in rows:counts[r["status"]]=counts.get(r["status"],0)+1
    return {"project":project,"rows":rows,"library_characters":list(characters.values()),"counts":counts,"warnings":warnings,"unmapped_source_animations":unmapped,"scope":"Explicit requirements only. Static binding evidence is not runtime playtesting."}
