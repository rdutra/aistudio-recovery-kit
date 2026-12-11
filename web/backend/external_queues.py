"""Read-only local adapters for externally managed production queues.

Operator configuration is local runtime state, not an HTTP-writeable setting.
Each adapter is a trusted local Python script which prints a JSON snapshot.
The adapter owns interpretation of controller state and execution priority.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit


def local_url(value):
    if not isinstance(value,str):return None
    try:
        u=urlsplit(value)
        if u.scheme=="http" and u.hostname in ("127.0.0.1","localhost","::1") and u.port and not (u.username or u.password):
            return value
    except ValueError:pass
    return None


def text(value,limit=500):
    return value[:limit] if isinstance(value,str) else ""


def sanitize(raw):
    if not isinstance(raw,dict) or not isinstance(raw.get("rows"),list):
        raise ValueError("Invalid adapter snapshot")
    rows=[]
    for r in raw["rows"][:2000]:
        if not isinstance(r,dict) or not isinstance(r.get("id"),str):continue
        rows.append({k:text(r.get(k),800 if k=="detail" else 200) for k in
                     ("id","group","status","owner","detail","generation_engine","actual_engine")})
    counts={}
    for r in rows:counts[r["group"]]=counts.get(r["group"],0)+1
    return {"mode":text(raw.get("mode"),100),"running":raw.get("running") is True,
            "rows":rows,"counts":counts,"truncated":len(raw["rows"])>2000,
            "manifest_pending":raw.get("manifest")!=raw.get("loaded_manifest")}


def snapshots(state):
    state=Path(state).resolve()
    config=state/"external-queues.json"
    if not config.is_file():return {"sources":[]}
    try:
        if config.stat().st_size>65536:raise ValueError()
        entries=json.loads(config.read_text())
        if not isinstance(entries,list) or len(entries)>8:raise ValueError()
    except (ValueError,OSError):
        return {"sources":[],"error":"Invalid local external queue configuration"}
    sources=[]
    for entry in entries:
        if not isinstance(entry,dict):continue
        sid=text(entry.get("id"),80)
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",sid):continue
        item={"id":sid,"name":text(entry.get("name"),160) or sid,
              "review_url":local_url(entry.get("review_url")),"operations_url":local_url(entry.get("operations_url")),
              "reachable":False,"rows":[],"counts":{}}
        try:
            # Only execute explicitly registered local scripts under the runtime
            # adapter directory. No API parameter controls the command or path.
            script=(state/"adapters"/str(entry["adapter"])).resolve(strict=True)
            if not script.is_relative_to(state/"adapters") or script.suffix!=".py" or not script.is_file():
                raise ValueError("Invalid adapter")
            result=subprocess.run([sys.executable,str(script)],cwd=state,
                                  capture_output=True,timeout=5,check=True)
            if len(result.stdout)>2*1024*1024:raise ValueError("Adapter response too large")
            item.update(sanitize(json.loads(result.stdout)))
            item["reachable"]=True
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):
            item["error"]="Controller snapshot unavailable; do not assume the queue is empty."
        sources.append(item)
    return {"sources":sources}
