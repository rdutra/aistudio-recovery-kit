"""Visual clip editor. Read-only rig inputs, immutable edited clip revisions."""
import json,os,re,subprocess,uuid,shutil,hashlib,fcntl
from pathlib import Path
from animation_editor import roots
from rig_inputs import bundle,fingerprint
from studio_jobs import Submit

def content_key(clip,rig,cp,rp):
    # Snapshot paths are rewritten at submission. Compare actual dependency
    # content, not filenames, timestamps or revision labels alone.
    c=json.loads(json.dumps(clip));r=json.loads(json.dumps(rig))
    def digest(base,value):return hashlib.sha256((base/Path(value)).read_bytes()).hexdigest()
    c.pop("rig",None)
    for k in ("previous_endpoint","expected_endpoint"):
        if c.get(k):c[k]=digest(cp.parent,c[k])
    for part in r["parts"]:part["image"]=digest(rp.parent,part["image"])
    r["palette"]=digest(rp.parent,r["palette"])
    r["references"]=[digest(rp.parent,x) for x in r["references"]]
    return hashlib.sha256(json.dumps([c,r],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def catalog(store,project_id):
    items=[];scopes=list(roots(store,project_id).values());scanned=0;seen=set()
    # Use the complete rig ledger, not the general queue's history limit.
    with store.tx() as c:
        sql="SELECT j.id,j.status,j.params,j.review_notes,a.job_id AS archived FROM studio_jobs j LEFT JOIN studio_job_archives a ON a.job_id=j.id WHERE j.kind='rig'"
        args=[]
        if project_id is not None:sql+=" AND j.project_id=?";args.append(project_id)
        jobs=c.execute(sql+" ORDER BY (a.job_id IS NOT NULL),j.updated_at DESC,j.id DESC",args).fetchall()
    by_content={}
    for j in jobs:
        try:
            folder=store.state/"job-inputs"/j["id"]
            clip,rig,cp,rp,_=bundle(json.loads(j["params"])["clip_path"],[folder])
            by_content.setdefault(content_key(clip,rig,cp,rp),(j["status"],j["id"],j["review_notes"],bool(j["archived"])))
        except (OSError,ValueError,TypeError,KeyError):continue
    # Existing standalone renders may predate the queue. Only recognize exact
    # source hashes, never infer approval from a technical PASS.
    renders={}
    for folder in sorted((store.root/"outputs").glob("rig-animations*")):
        for p in folder.glob("*/*/*/manifest.json"):
            try:
                m=json.loads(p.read_text())
                if m.get("pipeline") not in ("cutout-rig","weighted-rig"):continue
                inputs={str(Path(x["original"]).resolve()):x["sha256"] for x in m["input_hashes"]}
                for name in inputs:
                    if name.endswith(".json"):
                        renders.setdefault(name,[]).append((m,inputs))
            except (OSError,ValueError,TypeError,KeyError):continue
    for base in scopes:
        if not base.is_dir():continue
        for dirpath,dirs,files in os.walk(base):
            dirs[:]=sorted(d for d in dirs if not d.startswith(".") and d not in {"node_modules","__pycache__","source","originals","archives","studio-jobs","decoded_frames","frames","source_frames"})
            scanned+=1
            if scanned>20000:break
            if "rig.json" not in files and not Path(dirpath).is_relative_to(store.root/"outputs/rig-editor-clips"):continue
            for name in sorted(files):
                if name=="rig.json" or not name.endswith(".json"):continue
                try:
                    clip,rig,cp,rp,deps=bundle(Path(dirpath)/name,scopes)
                    if cp in seen:continue
                    seen.add(cp)
                    state="needs_rendering";job_id=None;review_notes=None
                    match=by_content.get(content_key(clip,rig,cp,rp))
                    if match and match[3]:continue
                    if match:state,job_id,review_notes,_=match
                    else:
                        hashes={str(x):hashlib.sha256(x.read_bytes()).hexdigest() for x in deps}
                        for m,inputs in renders.get(str(cp),[]):
                            if inputs==hashes and m.get("id")==clip["id"] and m.get("revision")==clip["revision"] and m.get("character")==rig["character"] and m.get("direction")==rig["direction"]:
                                state="rendered_unregistered" if m.get("technical_status")=="PASS" else "failed"
                                if state=="rendered_unregistered":break
                    family=clip["id"]
                    # Explicit historical naming exception: these board
                    # gesture IDs encoded their revision in the motion name.
                    if rig["character"]=="linda" and re.fullmatch(r"board_inspect_back_v[0-9]+",family):family="board_inspect_back"
                    items.append({"path":str(cp),"character":rig["character"],"direction":rig["direction"],"clip":clip["id"],"family":family,"revision":clip["revision"],"status":state,"job_id":job_id,"review_notes":review_notes,"reference":str((rp.parent/rig["references"][0]).resolve()) if rig["references"] else None,"character_revision":rig.get("character_revision"),"source_digest":fingerprint(deps),"modified":cp.stat().st_mtime})
                except (OSError,ValueError,TypeError,KeyError):continue
    # When a character has registered revision-specific rigs, keep older
    # source rigs in History and show the active character revision by default.
    if project_id is not None:
        with store.tx() as c:
            _, project = store.allowed_roots(c, project_id)
            import character_library
            character_library.schema(c)
            active = dict(c.execute("SELECT id,revision FROM library_current WHERE project_root=? AND kind='character'", (project["root"],)).fetchall())
        current_rigs = {i["character"] for i in items if i.get("character_revision") and active.get(i["character"]) == i["character_revision"]}
        for i in items:
            i["superseded"] = i["character"] in current_rigs and i.get("character_revision") != active.get(i["character"])
    groups={}
    for i in sorted(items,key=lambda x:(x["modified"],x["path"]),reverse=True):
        if i.get("superseded"):
            i["latest"]=False
            continue
        k=(i["character"],i["direction"],i["family"])
        i["latest"]=k not in groups;groups.setdefault(k,i["path"])
    return sorted(items,key=lambda x:(x["character"],x["direction"],x["family"],-x["modified"],x["path"]))

def load(store,project_id,path):
    clip,rig,cp,rp,files=bundle(path,roots(store,project_id).values())
    for part in rig["parts"]:part["image"]=str((rp.parent/part["image"]).resolve())
    clip["rig"]=str(rp)
    for k in ("previous_endpoint","expected_endpoint"):
        if clip.get(k):clip[k]=str((cp.parent/clip[k]).resolve())
    return {"clip":clip,"rig":rig,"source":str(cp),"source_digest":fingerprint(files)}

def save(store,project_id,source,digest,clip,title,submit):
    original=load(store,project_id,source)
    if original["source_digest"]!=digest:raise ValueError("Source changed; reload before saving")
    if len(json.dumps(clip))>512*1024:raise ValueError("Clip too large")
    permitted={"id","action","fps","frame_count","columns","loop","keyframes","contacts"}
    if set(clip)-permitted:raise ValueError("Unsupported clip fields")
    # Preserve exact endpoint constraints from the source. Never accept new file paths from the editor.
    c={**original["clip"],**clip,"revision":"edit_"+uuid.uuid4().hex[:12]}
    folder=store.root/"outputs"/"rig-editor-clips"/c["revision"];folder.mkdir(parents=True,exist_ok=False)
    path=folder/"clip.json"
    try:
        path.write_text(json.dumps(c,indent=2,allow_nan=False)+"\n")
        bundle(path,roots(store,project_id).values())
        py=store.root/"tools/sprite-processor/.venv/bin/python"
        tool=store.root/"tools/rig-animation/render_rig_animation.py"
        r=subprocess.run([str(py),str(tool),str(path),"--output-root",str(folder/"preflight"),"--dry-run"],capture_output=True,text=True,timeout=30)
        if r.returncode:raise ValueError(r.stderr[:500] or "Rig preflight failed")
        result={"path":str(path),"revision":c["revision"],"preflight":json.loads(r.stdout)}
        if submit:result["job"]=store.submit(Submit(title=title,project_id=project_id,kind="rig",params={"clip_path":str(path)}))
        return result
    except BaseException:
        shutil.rmtree(folder,ignore_errors=True);raise


def queue_saved(store,project_id,source,digest,title):
    """Queue an exact saved, not-yet-rendered revision without rewriting it."""
    with (store.state/"rig-editor-queue.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        clip,rig,cp,rp,deps=bundle(source,roots(store,project_id).values())
        if fingerprint(deps)!=digest:raise ValueError("Source changed; refresh library before rendering")
        wanted=content_key(clip,rig,cp,rp)
        with store.tx() as c:
            rows=c.execute("SELECT * FROM studio_jobs WHERE kind='rig' AND project_id IS ? ORDER BY updated_at DESC",(project_id,)).fetchall()
        for row in rows:
            try:
                folder=store.state/"job-inputs"/row["id"]
                a,b,x,y,_=bundle(json.loads(row["params"])["clip_path"],[folder])
                match=content_key(a,b,x,y)==wanted
            except (OSError,ValueError,KeyError,TypeError):continue
            if match:
                if row["status"] in ("queued","running","review","approved","cancel_requested"):return {"job":store.public(row),"existing":True}
                raise ValueError("This revision was already attempted. Edit and save a corrected revision instead.")
        entry=next((i for i in catalog(store,project_id) if i["path"]==str(cp)),None)
        if entry and entry["status"]=="rendered_unregistered":raise ValueError("An existing render needs review registration, not another render.")
        if entry and entry["status"]=="failed":raise ValueError("This revision failed QC. Edit it before rendering.")
        py=store.root/"tools/sprite-processor/.venv/bin/python"
        tool=store.root/"tools/rig-animation/render_rig_animation.py"
        probe=subprocess.run([str(py),str(tool),str(cp),"--output-root",str(store.state/"rig-preflight"),"--dry-run"],capture_output=True,text=True,timeout=30)
        if probe.returncode:raise ValueError(probe.stderr[:500] or "Rig preflight failed")
        if fingerprint(deps)!=digest:raise ValueError("Source changed during preflight")
        j=store.submit(Submit(title=title,project_id=project_id,kind="rig",params={"clip_path":str(cp)}))
        return {"job":j,"existing":False}
