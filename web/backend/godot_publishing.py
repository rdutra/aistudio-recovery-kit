"""Godot-only, explicit, revision-bound publisher. No automatic gameplay edits."""
from __future__ import annotations
import hashlib,json,os,re,shutil,sys,tempfile,fcntl,uuid
from pathlib import Path
from datetime import datetime,timezone
from dataclasses import dataclass
from external_queues import entries
import validation_workspace as validation

def sha(data):return hashlib.sha256(data).hexdigest()
def encode(v):return (json.dumps(v,indent=2,ensure_ascii=False)+"\n").encode()
def filehash(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def path_in(root,rel):
    p=Path(rel)
    if p.is_absolute() or ".." in p.parts or not p.parts or any(x.startswith(".") for x in p.parts):raise ValueError("Unsafe project path")
    q=root/p
    for parent in [q,*q.parents]:
        if parent==root:break
        if parent.is_symlink():raise ValueError("Symlink target refused")
    if not q.resolve().is_relative_to(root):raise ValueError("Path outside project")
    return q
def identity(s):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}",s):raise ValueError("Invalid publish identity")
    return s
def checked_project(project):
    if project["engine"]!="godot":raise ValueError("Publishing is only available for Godot projects")
    root=Path(project["root"]).resolve(strict=True)
    if str(root)!=project["root"] or not (root/"project.godot").is_file():raise ValueError("Registered root is not a Godot project")
    return root
def export_root(project,root):
    a=Path(project.get("asset_root") or root/"assets").resolve()
    if not a.is_relative_to(root):raise ValueError("Publishing needs a project-local asset directory")
    return (a.relative_to(root)/"aistudio").as_posix()
def safe_output(root,p):
    q=Path(p).resolve(strict=True)
    if not q.is_relative_to(root) or not q.is_file():raise ValueError("Invalid source artifact")
    return q
@dataclass
class Change:
    path:str
    data:bytes
    before:str|None
    @property
    def after(self):return sha(self.data)
def add(changes,root,path,data,expected=None):
    p=path_in(root,path)
    before=filehash(p) if p.is_file() else None
    if p.exists() and not p.is_file():raise ValueError("Target is not a file")
    after=sha(data)
    if before==after:return
    if before is not None and before!=expected:raise ValueError("Target changed or would overwrite unrelated file: "+path)
    if before is None and expected is not None:raise ValueError("Mapped target is missing: "+path)
    if any(x.path==path for x in changes):raise ValueError("Duplicate publish target")
    changes.append(Change(path,data,before))
def source_entry(state,project,source):
    e=next((e for e in entries(state) if e["id"]==source),None)
    if not e or e.get("project_id")!=project["id"] or e.get("publishing_project_root")!=project["root"] or not e.get("validation_adapter"):raise ValueError("Source is not mapped to this project")
    return e

def spriteframes(clips,existing=None):
    ext=[];sub=[];anim=[]
    for name,path,c in clips:
        identity(name)
        if not re.fullmatch(r"[A-Za-z0-9_./-]+",path):raise ValueError("Unsupported resource path")
        n=c["frame_count"];cols=c["columns"];rows=c["rows"];w,h=c["cell_size"];fps=c["fps"]
        if not all(type(x)==int and 0<x<=8192 for x in (n,cols,rows,w,h)) or n>512 or n>cols*rows or not 0<float(fps)<=120:raise ValueError("Invalid clip geometry")
        key="aistudio_"+name
        ext.append(f'[ext_resource type="Texture2D" path="res://{path}" id="{key}"]')
        frames=[]
        for i in range(n):
            sid=f"{key}_{i}"
            sub.append(f'[sub_resource type="AtlasTexture" id="{sid}"]\natlas = ExtResource("{key}")\nregion = Rect2({(i%cols)*w}, {(i//cols)*h}, {w}, {h})')
            frames.append('{ "duration": 1.0, "texture": SubResource("'+sid+'") }')
        anim.append('{ "frames": ['+", ".join(frames)+'], "loop": '+str(bool(c["loop"])).lower()+', "name": &"'+name+'", "speed": '+str(float(fps))+' }')
    if existing is None:return ('[gd_resource type="SpriteFrames" format=3]\n\n'+'\n\n'.join(ext+sub)+'\n\n[resource]\nanimations = ['+',\n'.join(anim)+']\n').encode()
    # Narrow support for an existing standard resource with one animations array.
    # Never rewrite a resource containing a conflicting animation or ID.
    if not existing.startswith('[gd_resource type="SpriteFrames"') or existing.count("\n[resource]\nanimations = [")!=1 or not existing.rstrip().endswith("]"):raise ValueError("Unsupported existing SpriteFrames structure")
    for name,_,_ in clips:
        if re.search(r'"name"\s*:\s*&?"'+re.escape(name)+r'"',existing) or '"aistudio_'+name+'"' in existing:raise ValueError("Existing clip needs explicit replacement mapping")
    first=existing.find("[sub_resource ")
    if first<0:first=existing.index("[resource]")
    existing=existing[:first]+"\n\n".join(ext)+"\n\n"+existing[first:]
    at=existing.index("[resource]")
    existing=existing[:at]+"\n\n".join(sub)+"\n\n"+existing[at:]
    i=existing.rfind("]")
    sep="" if existing[:i].rstrip().endswith("[") else ",\n"
    return (existing[:i]+sep+",\n".join(anim)+existing[i:]).encode()

def mapped_config(state,project,source,item):
    p=state/"godot-publishing.json"
    if not p.exists():return None
    cfg=json.loads(p.read_text())
    return next((x for x in cfg if x["project_root"]==project["root"] and x["source"]==source and x["item"]==item),None)

def production_plan(store,project,source,item,digest,root):
    e=source_entry(store.state,project,source);identity(item)
    result=validation.invoke(store.state,source,{"action":"publish_evidence","id":item,"digest":digest})
    r=result["review"];m=result["family"]
    if r["decision"]!="VISUAL_APPROVED" or not all(m["boundary_checks"].values()) or m.get("missing_stop"):raise ValueError("A complete technically verified owner-approved family is required")
    out=(store.root/"outputs").resolve();folder=Path(result["folder"]).resolve(strict=True)
    if not folder.is_relative_to(out) or filehash(folder/"family_manifest.json")!=r["manifest_sha256"]:raise ValueError("Approved family changed")
    mapping=mapped_config(store.state,project,source,item)
    if mapping and mapping["approval_sha256"]!=r["manifest_sha256"]:raise ValueError("Mapped publishing target requires a new revision mapping")
    changes=[];clips=[];published=[]
    base=export_root(project,root)+"/"+identity(source)+"/"+item+"/"+r["manifest_sha256"][:16] if not mapping else mapping["base"]
    for name,c in m["clips"].items():
        identity(name)
        a=safe_output(out,folder/name/"sheet_rgba.png")
        if a.stat().st_size>128*1024*1024:raise ValueError("Atlas exceeds publication limit")
        raw=a.read_bytes()
        if sha(raw)!=c["file_sha256"]["sheet_rgba.png"]:raise ValueError("Approved atlas changed")
        dest=base+("/"+name if not mapping else "_"+name)
        clipname=mapping["clip_names"][name] if mapping else name
        meta={k:c[k] for k in ("fps","frame_count","columns","rows","loop","cell_size","anchor")}
        manifest={"animation":meta,"review":r,"source_review":r,"owner_review":r,"source_atlas_sha256":sha(raw),"source_atlas":str(a),"source_family":str(folder/"family_manifest.json"),"technical_status":"Verified registered family","production_approval":False}
        for filename,data in (("sheet_rgba.png",raw),("manifest.json",encode(manifest))):
            target=dest+"/"+filename;add(changes,root,target,data,(mapping or {}).get("expected",{}).get(target))
        clips.append((clipname,dest+"/sheet_rgba.png",c));published.append(dest+"/manifest.json")
    resource=mapping["resource"] if mapping else base+"/animation.tres"
    if mapping:
        original=path_in(root,resource);old=original.read_text()
        # Re-publishing exact already integrated bytes is idempotent via receipt.
        if filehash(original)!=mapping["expected"][resource]:raise ValueError("SpriteFrames resource changed; refresh mapping before publishing")
        data=spriteframes(clips,old)
    else:data=spriteframes(clips)
    add(changes,root,resource,data,(mapping or {}).get("expected",{}).get(resource))
    if mapping:
        for patch in mapping.get("patches",[]):
            p=path_in(root,patch["path"]);old=p.read_text()
            if filehash(p)!=mapping["expected"][patch["path"]]:raise ValueError("Mapped gameplay file changed")
            for a,b in patch["replacements"]:
                if old.count(a)!=1:raise ValueError("Binding patch no longer uniquely matches")
                old=old.replace(a,b,1)
            add(changes,root,patch["path"],old.encode(),mapping["expected"][patch["path"]])
        if mapping.get("index"):
            path=mapping["index"];p=path_in(root,path);idx=json.loads(p.read_text())
            for _,dest,c in clips:
                idx[Path(dest).parent.name]={k:c[k] for k in ("fps","frame_count","columns","rows","loop","cell_size")}
            add(changes,root,path,encode(idx),mapping["expected"][path])
    return changes,{"mode":"mapped" if mapping else "export","resource":resource,"manifests":published,"approval":r["manifest_sha256"],"binding":"Mapped gameplay edits included" if mapping else "Standalone SpriteFrames; gameplay integration is separate"}

def direct_plan(store,project,item,digest,root):
    j=store.get(identity(item))
    if j["project_id"]!=project["id"] or j["status"]!="approved" or j["kind"]=="production" or j["artifact_digest"]!=digest or j["qa_status"] in ("FAIL","REVIEW_REQUIRED","BLOCKED"):raise ValueError("Only approved direct assets belonging to this project may be published")
    inventory,h=store.inventory(item)
    if h!=digest:raise ValueError("Approved direct bundle changed")
    base=export_root(project,root)+"/studio/"+item
    changes=[];files=[]
    # Direct publication is a media export, never automatic script/scene creation.
    supported={".png",".jpg",".jpeg",".webp",".mp3",".wav",".ogg",".ogv",".mp4",".webm",".gif"}
    selected=[a for a in inventory if Path(a["path"]).suffix.lower() in supported]
    if len(selected)>199 or sum(a["bytes"] for a in selected)>512*1024*1024:raise ValueError("Approved media exceeds publication limits")
    for a in selected:
        p=safe_output(store.output_dir(item).resolve(),store.output_dir(item)/a["path"]);data=p.read_bytes()
        if sha(data)!=a["sha256"]:raise ValueError("Approved media changed")
        target=base+"/"+a["path"];add(changes,root,target,data);files.append(target)
    if not files:raise ValueError("No supported media in approved bundle")
    add(changes,root,base+"/publication.json",encode({"job_id":item,"artifact_digest":digest,"files":files}))
    return changes,{"mode":"export","resource":base,"manifests":[],"approval":digest,"binding":"Media export only; formats such as MP4/GIF may require conversion for Godot runtime use"}

def receipt_dir(store,project,source,item):
    key=sha(encode([project["root"],source,item]))
    return store.state/"publications"/key

def plan(store,project,source,item,digest):
    root=checked_project(project);identity(item)
    if source!="studio":source_entry(store.state,project,source)
    history=receipt_dir(store,project,source,item)
    for p in history.glob("*/receipt.json"):
        if json.loads(p.read_text()).get("status") in ("prepared","rollback_incomplete"):raise ValueError("Unresolved publication receipt; inspect backups before publishing")
    for p in sorted(history.glob("*/receipt.json"),reverse=True):
        r=json.loads(p.read_text())
        if r.get("status")=="published" and r.get("evidence_digest")==digest and all(path_in(root,x["path"]).is_file() and filehash(path_in(root,x["path"]))==x["after"] for x in r["files"]):
            # Current source approval must still be valid; don't trust receipt alone.
            if source=="studio":
                j=store.get(item)
                if j["status"]!="approved" or j["project_id"]!=project["id"] or store.inventory(item)[1]!=digest:raise ValueError("Approved bundle changed")
            else:validation.invoke(store.state,source,{"action":"publish_evidence","id":item,"digest":digest})
            return [],{**r["details"],"already_published":True},root
    changes,details=direct_plan(store,project,item,digest,root) if source=="studio" else production_plan(store,project,source,item,digest,root)
    if len(changes)>200 or sum(len(x.data) for x in changes)>512*1024*1024:raise ValueError("Publication exceeds bounded file or byte limit")
    return changes,details,root
def descriptor(changes,details,digest):
    files=[{"path":x.path,"before":x.before,"after":x.after,"bytes":len(x.data),"operation":"replace" if x.before else "create"} for x in changes]
    return {"files":files,"details":details,"plan_digest":sha(encode([digest,details,files]))}
def preview(store,project,source,item,digest):
    changes,details,_=plan(store,project,source,item,digest)
    return descriptor(changes,details,digest)
def atomic(p,data):
    p.parent.mkdir(parents=True,exist_ok=True)
    mode=p.stat().st_mode & 0o777 if p.exists() else 0o644
    with tempfile.NamedTemporaryFile("wb",dir=p.parent,prefix=".aistudio-",delete=False) as f:
        f.write(data);f.flush();os.fsync(f.fileno());tmp=Path(f.name)
    try:os.chmod(tmp,mode);os.replace(tmp,p)
    finally:tmp.unlink(missing_ok=True)
def publish(store,project,source,item,digest,plan_digest):
    root=checked_project(project)
    lockdir=store.state/"publications";lockdir.mkdir(parents=True,exist_ok=True)
    with (lockdir/(sha(root.as_posix().encode())+".lock")).open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        changes,details,root=plan(store,project,source,item,digest);desc=descriptor(changes,details,digest)
        if desc["plan_digest"]!=plan_digest:raise ValueError("Publish plan changed; preview again")
        if not changes:return {"status":"already_published","details":details,"files":[]}
        dest=receipt_dir(store,project,source,item)/(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")+"-"+uuid.uuid4().hex[:8])
        dest.mkdir(parents=True);backup=dest/"before";backup.mkdir()
        record={**desc,"status":"prepared","project_root":str(root),"source":source,"item":item,"evidence_digest":digest}
        for c in changes:
            p=path_in(root,c.path)
            if c.before:
                data=p.read_bytes()
                if sha(data)!=c.before:raise ValueError("Target changed before backup")
                atomic(backup/c.path,data)
            elif p.exists():raise ValueError("Target appeared before backup")
        atomic(dest/"receipt.json",encode(record))
        applied=[]
        try:
            for c in changes:
                p=path_in(root,c.path)
                if (filehash(p) if p.is_file() else None)!=c.before:raise ValueError("Target changed during publish")
                atomic(p,c.data);applied.append(c)
            for c in changes:
                if filehash(path_in(root,c.path))!=c.after:raise ValueError("Published bytes differ")
        except Exception:
            failures=[]
            for c in reversed(applied):
                try:
                    p=path_in(root,c.path)
                    if filehash(p)!=c.after:raise ValueError("Concurrent edit")
                    if c.before:atomic(p,(backup/c.path).read_bytes())
                    else:p.unlink()
                except Exception:failures.append(c.path)
            record["status"]="rollback_incomplete" if failures else "rolled_back";record["rollback_failures"]=failures
            atomic(dest/"receipt.json",encode(record))
            raise ValueError("Publication failed; "+("manual recovery required: "+str(dest) if failures else "applied files rolled back"))
        record["status"]="published";atomic(dest/"receipt.json",encode(record))
        return {"status":"published","details":details,"files":desc["files"],"receipt":str(dest/"receipt.json")}
