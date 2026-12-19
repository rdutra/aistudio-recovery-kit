"""Visual animation authoring: scoped file browser, CPU preflight and immutable queue admission."""
from __future__ import annotations
import hashlib,json,subprocess,tempfile,shutil,math
from pathlib import Path
from jsonschema import Draft202012Validator
from studio_jobs import Submit,sha,IMAGE

def roots(store,project_id):
    with store.tx() as c:
        paths,project=store.allowed_roots(c,project_id)
    return {"outputs":paths[0],**({"project":paths[1]} if project_id is not None else {})}

def resolve_input(store,project_id,value,ext=None):
    p=Path(value).expanduser()
    if not p.is_absolute():raise ValueError("Use a selected file or absolute path")
    p=p.resolve(strict=True)
    if not any(p.is_relative_to(r) for r in roots(store,project_id).values()):raise ValueError("Input outside selected project and shared outputs")
    if ext is not None and (not p.is_file() or p.suffix.lower() not in ext or p.stat().st_size>(1024**2 if ext=={".json"} else 50*1024**2)):raise ValueError("Invalid or oversized input file")
    return p

def browse(store,project_id,scope,relative,kind):
    base=roots(store,project_id).get(scope)
    if base is None:raise ValueError("Unknown input scope")
    p=Path(relative)
    if p.is_absolute() or ".." in p.parts:raise ValueError("Invalid directory")
    folder=(base/p).resolve(strict=True)
    if not folder.is_relative_to(base) or not folder.is_dir():raise ValueError("Invalid directory")
    items=[];truncated=False
    for i,child in enumerate(folder.iterdir()):
        if i>=5000:truncated=True;break
        if child.name.startswith(".") or child.is_symlink() or child.name in ("node_modules","__pycache__","decoded_frames","frames","source_frames"):continue
        if child.is_dir():items.append({"name":child.name,"path":str(child.relative_to(base)),"directory":True})
        elif child.suffix.lower() in (IMAGE if kind=="image" else {".json"}) and child.is_file():
            items.append({"name":child.name,"path":str(child.relative_to(base)),"absolute":str(child),"directory":False})
    items.sort(key=lambda a:(not a["directory"],a["name"].casefold()))
    return {"items":items[:500],"truncated":truncated or len(items)>500,"directory":str(folder.relative_to(base)),"root":str(base)}

def palette_info(store,project_id,value):
    p=resolve_input(store,project_id,value,{".json"})
    doc=json.loads(p.read_text())
    colors=doc.get("colors",doc.get("swatches"))
    if isinstance(colors,dict):colors=list(colors.values())
    if not isinstance(colors,list) or not colors or len(colors)>255:raise ValueError("Select a fixed RGB palette with 1–255 colors")
    rgb=[x.get("rgb") if isinstance(x,dict) else x for x in colors]
    if any(not isinstance(x,list) or len(x)!=3 or any(type(v)!=int or not 0<=v<=255 for v in x) for x in rgb):raise ValueError("Invalid RGB palette")
    version=doc.get("version","")
    return {"version":str(version)[:200] if version is not None else "", "colors":rgb}

def inspect_spec(store,project_id,spec,stage):
    # Only editor-supported configuration, not arbitrary extension payloads.
    if not isinstance(spec,dict):raise ValueError("Spec must be an object")
    if len(json.dumps(spec))>128*1024:raise ValueError("Specification exceeds editor size limit")
    schema=json.loads((store.root/"tools/game-animation/animation.schema.json").read_text())
    err=next(Draft202012Validator(schema).iter_errors(spec),None)
    if err:raise ValueError("Invalid specification: "+err.message[:350])
    s=json.loads(json.dumps(spec));out=s["output_requirements"];g=s["generation"]
    if set(out.get("matte",{}))-{"method"} or out.get("matte",{}).get("method","screen_v2") not in ("screen_v2",):raise ValueError("Unsupported matte override")
    if out.get("qa") or out.get("handoff") or out.get("continuity") or out.get("source_crop"):raise ValueError("Use the advanced JSON submission for custom QA, handoff, continuity or crop options")
    w,h=out["frame_size"];x,y=out["anchor"].get("px",[-1,-1])
    if not math.isfinite(out.get("scale",1)) or not .01<=out.get("scale",1)<=8:raise ValueError("Scale must be .01–8")
    if not math.isfinite(s["duration_seconds"]):raise ValueError("Duration must be finite")
    if not (16<=w<=2048 and 16<=h<=2048 and 0<=x<w and 0<=y<h):raise ValueError("Frame size must be 16–2048 px and anchor must lie inside the cell")
    if not (1<=out["columns"]<=16 and 1<=out["target_fps"]<=30 and 1<=out.get("playback_fps",out["target_fps"])<=60):raise ValueError("Invalid atlas columns or FPS")
    if w*out["columns"]>16384 or h*((int(s["duration_seconds"]*out["target_fps"])+out["columns"]+1)//out["columns"])>16384:raise ValueError("Estimated atlas exceeds 16384 px")
    if not 0<=g.get("seed",42)<=2147483647 or not 0<g.get("job_timeout_seconds",3600)<=7200:raise ValueError("Invalid seed or timeout")
    if len(s.get("character_references",[]))>8 or any(v>1024 for v in s["preparation"].get("padding_px",{}).values()):raise ValueError("Too many references or excessive padding")
    if s["loop_behavior"]=="loop" and s["action"] in ("turning","sitting_down","standing_up","transition"):raise ValueError("Use a one-shot transition for this action")
    if g.get("engine","ltx")=="h3":
        length={"3s":3,"5s":5,"10s":10,"10s_dense":10,"15s":15}.get(g.get("h3_length","3s"))
        if s["duration_seconds"]!=length:raise ValueError("H3 duration must match its length preset")
    elif s["duration_seconds"]>15:raise ValueError("LTX editor duration must be at most 15 seconds")
    records=[];seen={}
    def copy(value,ext):
        p=resolve_input(store,project_id,value,ext)
        if p not in seen:
            if sum(r["bytes"] for r in records)+p.stat().st_size>200*1024**2:raise ValueError("Editor inputs exceed 200 MiB")
            dest=stage/(str(len(seen))+p.suffix.lower());shutil.copyfile(p,dest)
            h=sha(dest);seen[p]=dest;records.append({"path":str(p),"sha256":h,"bytes":dest.stat().st_size})
            if sha(p)!=h:raise ValueError("Input changed during validation")
        return str(seen[p])
    for k in ("starting_image","end_image","previous_endpoint"):
        if s.get(k):s[k]=copy(s[k],IMAGE)
    for r in s.get("character_references",[]):r["path"]=copy(r["path"],IMAGE)
    s["palette"]["path"]=copy(s["palette"]["path"],{".json"})
    if s.get("character_library"):
        from character_library import verify_spec
        with store.tx() as c:
            _,project=store.allowed_roots(c,project_id)
            verify_spec(c,store,project,s,stage)
    f=stage/"animation.json";f.write_text(json.dumps(s,indent=2))
    tool=store.root/"tools/game-animation/editor_preflight.py";py=store.root/"tools/sprite-processor/.venv/bin/python"
    proc=subprocess.run([str(py),str(tool),str(f)],capture_output=True,timeout=25,check=False)
    if proc.returncode!=0:raise ValueError("Animation preflight failed: "+proc.stdout.decode(errors="replace")[:600])
    check=json.loads(proc.stdout)
    digest=hashlib.sha256(json.dumps([project_id,spec,records],sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return f,{"digest":digest,"inputs":records,"preflight":check,"spec":spec}

def validate(store,project_id,spec):
    folder=store.root/"outputs";folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".animation-editor-",dir=folder) as tmp:
        return inspect_spec(store,project_id,spec,Path(tmp))[1]
def submit(store,project_id,title,spec,digest,correction_of=None):
    folder=store.root/"outputs";folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".animation-editor-",dir=folder) as tmp:
        f,result=inspect_spec(store,project_id,spec,Path(tmp))
        if result["digest"]!=digest:raise ValueError("Specification or reference bytes changed; validate again")
        return store.submit(Submit(title=title,kind="animation",project_id=project_id,params={"spec_path":str(f)}),correction_of=correction_of)
