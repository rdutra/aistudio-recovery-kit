"""Structured review adapters, isolated from the legacy HTTP server.

Only operator-registered local scripts can be invoked. Browser input supplies
typed review IDs and decisions, never commands or filesystem locations.
"""
from __future__ import annotations
import json,re,subprocess,sys
from pathlib import Path
from external_queues import entries,text

def sources(state,project_id=None):
    return [{"id":e["id"],"name":text(e.get("name"),160) or e["id"]} for e in entries(Path(state)) if isinstance(e.get("validation_adapter"),str) and (project_id is None or e.get("project_id")==project_id)]

def invoke(state,source,payload):
    state=Path(state).resolve()
    entry=next((e for e in entries(state) if e["id"]==source and isinstance(e.get("validation_adapter"),str)),None)
    if entry is None:raise LookupError("Unknown validation source")
    script=(state/"adapters"/entry["validation_adapter"]).resolve(strict=True)
    if not script.is_relative_to(state/"adapters") or script.suffix!=".py" or not script.is_file():raise ValueError("Invalid validation adapter")
    result=subprocess.run([sys.executable,str(script)],input=json.dumps(payload).encode(),cwd=state,capture_output=True,timeout=30,check=True)
    if len(result.stdout)>4*1024*1024:raise ValueError("Validation response too large")
    data=json.loads(result.stdout)
    if not isinstance(data,dict) or data.get("ok") is not True:raise ValueError(text(data.get("error"),500) if isinstance(data,dict) else "Invalid validation response")
    return data

def identifier(s):
    if not isinstance(s,str) or not re.fullmatch(r"[A-Za-z0-9_:-]{1,200}",s):raise ValueError("Invalid review identity")
    return s

def catalog(state,source):
    d=invoke(state,source,{"action":"catalog"})
    if not isinstance(d.get("items"),list) or len(d["items"])>2000:raise ValueError("Invalid review catalog")
    rows=[];seen=set()
    for r in d["items"]:
        i=identifier(r["id"])
        if i in seen:raise ValueError("Duplicate review identity")
        seen.add(i)
        rows.append({**{k:text(r.get(k),2000 if k=="note" else 240) for k in ("id","title","kind","group","status","revision","owner","note")},"reviewable":r.get("reviewable") is True,"has_evidence":r.get("has_evidence") is True,"has_rejection":r.get("has_rejection") is True,"rejection_count":max(0,min(10000,int(r.get("rejection_count") or 0)))})
    return {"items":rows}

def detail(state,source,item,outputs):
    d=invoke(state,source,{"action":"detail","id":identifier(item)})["item"]
    if d["id"]!=item:raise ValueError("Review identity mismatch")
    root=Path(outputs).resolve();assets=[]
    if len(d.get("assets",[]))>100:raise ValueError("Too many review assets")
    for a in d.get("assets",[]):
        p=Path(a["path"])
        if p.is_absolute() or ".." in p.parts:raise ValueError("Invalid review asset path")
        resolved=(root/p).resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file() or resolved.suffix.lower() not in (".png",".gif",".webp",".jpg",".jpeg",".json",".mp4",".webm",".wav",".mp3"):raise ValueError("Invalid review asset")
        assets.append({"path":str(p),"label":text(a.get("label"),240),"role":text(a.get("role"),100),"sha256":text(a.get("sha256"),64)})
    digest=d.get("digest","")
    if not re.fullmatch("[0-9a-f]{64}",digest):raise ValueError("Invalid review digest")
    return {**{k:text(d.get(k),5000 if k in ("note","summary") else 240) for k in ("id","title","kind","group","status","revision","owner","note","summary")},"assets":assets,"digest":digest,"reviewable":d.get("reviewable") is True,"review_mode":text(d.get("review_mode"),100),"metadata":d.get("metadata",{}),"history":d.get("history",[])[:100]}

def decision(state,source,payload):
    identifier(payload["id"])
    if not re.fullmatch("[0-9a-f]{64}",payload["digest"]):raise ValueError("Invalid digest")
    d=invoke(state,source,{"action":"decision",**payload})
    return {"message":text(d.get("message"),500)}

def operations(state,source):
    d=invoke(state,source,{"action":"operations"})
    return d["operations"]
