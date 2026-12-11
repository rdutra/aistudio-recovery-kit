"""Trusted, locally configured external-controller adapters.

HTTP callers can invoke only named capabilities declared by an operator.
No command, interpreter, executable path or shell argument is supplied by clients.
"""
from __future__ import annotations
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ACTIONS={"pause","resume","reorder","hold","release","cancel_active","review"}
def local_url(value):
    if not isinstance(value,str):return None
    try:
        u=urlsplit(value)
        if u.scheme=="http" and u.hostname in ("127.0.0.1","localhost","::1") and u.port and not (u.username or u.password):return value
    except ValueError:pass
    return None
def text(value,limit=500):return value[:limit] if isinstance(value,str) else ""
def sanitize(raw):
    if not isinstance(raw,dict) or not isinstance(raw.get("rows"),list):raise ValueError("Invalid adapter snapshot")
    rows=[]
    for r in raw["rows"][:2000]:
        if not isinstance(r,dict) or not isinstance(r.get("id"),str):continue
        item={k:text(r.get(k),800 if k=="detail" else 200) for k in ("id","group","status","owner","detail","generation_engine","actual_engine","lane","provider_job_id","work_key","planned_engine","asset_type")}
        item["actions"]=[a for a in r.get("actions",[]) if isinstance(a,str) and a in ACTIONS]
        rows.append(item)
    counts={}
    for r in rows:counts[r["group"]]=counts.get(r["group"],0)+1
    return {"mode":text(raw.get("mode"),100),"running":raw.get("running") is True,
            "resume_pending":raw.get("resume") is True,"rows":rows,"counts":counts,
            "token":text(raw.get("token"),128),"truncated":len(raw["rows"])>2000,
            "manifest_pending":raw.get("manifest")!=raw.get("loaded_manifest")}
def entries(state):
    config=state/"external-queues.json"
    if not config.is_file():return []
    if config.stat().st_size>65536:raise ValueError("Invalid local external queue configuration")
    entries=json.loads(config.read_text())
    if not isinstance(entries,list) or len(entries)>8:raise ValueError("Invalid local external queue configuration")
    if any(not isinstance(e,dict) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",text(e.get("id"),80)) for e in entries):raise ValueError("Invalid adapter entry")
    if len({e["id"] for e in entries})!=len(entries):raise ValueError("Duplicate adapter ID")
    return entries
def invoke(state,entry,payload=None):
    script=(state/"adapters"/str(entry["adapter"])).resolve(strict=True)
    if not script.is_relative_to(state/"adapters") or script.suffix!=".py" or not script.is_file():raise ValueError("Invalid adapter")
    cmd=[sys.executable,str(script)]
    if payload is not None:cmd.append("action")
    result=subprocess.run(cmd,cwd=state,input=json.dumps(payload).encode() if payload is not None else None,
                          capture_output=True,timeout=15 if payload is not None else 5,check=True)
    if len(result.stdout)>2*1024*1024:raise ValueError("Adapter response too large")
    return json.loads(result.stdout)
def snapshots(state):
    state=Path(state).resolve()
    try:configured=entries(state)
    except (ValueError,OSError):return {"sources":[],"error":"Invalid local external queue configuration"}
    sources=[]
    for entry in configured:
        item={"id":entry["id"],"name":text(entry.get("name"),160) or entry["id"],
              "review_url":local_url(entry.get("review_url")),"operations_url":local_url(entry.get("operations_url")),
              "validation_available":isinstance(entry.get("validation_adapter"),str),"reachable":False,"rows":[],"counts":{},"unified":entry.get("unified") is True,"capabilities":[a for a in entry.get("actions",[]) if isinstance(a,str) and a in ACTIONS]}
        try:item.update(sanitize(invoke(state,entry)));item["reachable"]=True
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
            item["error"]="Controller snapshot unavailable; do not assume the queue is empty."
        sources.append(item)
    return {"sources":sources}
def action(state,source,payload):
    state=Path(state).resolve()
    entry=next((e for e in entries(state) if e["id"]==source),None)
    if not entry:raise LookupError("Unknown external queue")
    if entry.get("unified") is True and payload.get("action") not in ("review","cancel_active"):raise ValueError("Use the unified studio queue controls")
    if payload.get("action")=="review" and entry.get("validation_adapter"):raise ValueError("Use the integrated Review & Validation workspace")
    if payload.get("action") not in ACTIONS or payload["action"] not in entry.get("actions",[]):raise ValueError("Controller does not support this action")
    result=invoke(state,entry,payload)
    if not isinstance(result,dict):raise ValueError("Invalid action response")
    if result.get("ok") is not True:raise ValueError(text(result.get("error"),500) or "Controller rejected action")
    return {"ok":True,"message":text(result.get("message"),500)}
def dispatch_hold(state):
    data=snapshots(state)
    if data.get("error"):return "External queue configuration unavailable; dispatch held"
    for s in data["sources"]:
        if not s["reachable"]:return "External controller telemetry unavailable; dispatch held"
        if s["running"] or s["resume_pending"]:return "Waiting for "+s["name"]+" to finish or pause"
        if any(r["group"]=="Active" for r in s["rows"]):return "External controller has unresolved active work: "+s["name"]
        if s["mode"] not in ("PAUSED","STOPPED","FINISHED_CANDIDATES","NOT_STARTED"):
            return "External controller requires reconciliation: "+s["name"]
    return None


def candidate(state,source,job_id):
    state=Path(state).resolve()
    entry=next((e for e in entries(state) if e["id"]==source),None)
    if not entry:raise LookupError("Unknown external queue")
    if "review" not in entry.get("actions",[]):raise ValueError("Controller does not support candidate review")
    result=invoke(state,entry,{"action":"candidate","job_id":job_id})
    if not isinstance(result,dict) or result.get("ok") is not True:raise ValueError(text(result.get("error"),500) if isinstance(result,dict) else "Candidate unavailable")
    c=result["candidate"]
    if c.get("job_id")!=job_id or not re.fullmatch(r"[0-9a-f]{64}",c.get("digest","")):raise ValueError("Invalid candidate identity")
    previews=[]
    for p in c.get("previews",[])[:12]:
        path=Path(p["path"])
        if path.is_absolute() or ".." in path.parts or path.suffix.lower() not in (".gif",".png",".webp"):raise ValueError("Invalid preview path")
        previews.append({"path":str(path),"label":text(p.get("label"),160)})
    if not previews:raise ValueError("No candidate previews")
    return {"job_id":job_id,"revision":text(c.get("revision"),120),"digest":c["digest"],"previews":previews}
