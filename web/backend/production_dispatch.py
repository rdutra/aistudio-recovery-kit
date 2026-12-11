"""Import trusted production work into the single SQLite dispatch ledger.

The adapter supplies stable work keys; historical attempts and cancellation
tombstones prevent repeated imports. Only the worker may execute adapters.
"""
from __future__ import annotations
import hashlib,json,re,sys
from pathlib import Path
from studio_jobs import now,encode
from external_queues import entries,snapshots
from queue_labels import production_info

def config(state,source):
    matches=[e for e in entries(Path(state)) if e["id"]==source and e.get("unified") is True]
    if len(matches)!=1:raise ValueError("Production source is not registered for unified execution")
    return matches[0]

def sync(store):
    snapshot=snapshots(store.state)
    if snapshot.get("error"):raise ValueError(snapshot["error"])
    configured={e["id"]:e for e in entries(store.state) if e.get("unified") is True}
    for s in snapshot["sources"]:
        if s["id"] not in configured:continue
        if not s["reachable"]:raise ValueError("Production catalog unavailable: "+s["name"])
        if s.get("truncated"):raise ValueError("Production catalog truncated; import refused")
        source=s["id"];e=configured[source]
        pending={}
        for r in s["rows"]:
            key=r.get("work_key","")
            if r["group"] not in ("Queued","Owner actions") or not re.fullmatch("[0-9a-f]{64}",key):continue
            lineage=hashlib.sha256((source+":"+r["id"]+":"+key).encode()).hexdigest()
            if lineage in pending:raise ValueError("Duplicate production task")
            pending[lineage]=r
        with store.tx() as c:
            # Keep the catalog and the dispatch ledger in the same database;
            # source artifacts and review history stay in their original format.
            c.execute("CREATE TABLE IF NOT EXISTS production_catalog(source TEXT PRIMARY KEY,snapshot TEXT NOT NULL,updated_at TEXT NOT NULL)")
            c.execute("INSERT INTO production_catalog VALUES(?,?,?) ON CONFLICT(source) DO UPDATE SET snapshot=excluded.snapshot,updated_at=excluded.updated_at",(source,encode(s),now()))
            rows=c.execute("SELECT * FROM studio_jobs WHERE kind='production'").fetchall()
            existing={}
            for row in rows:
                p=json.loads(row["params"])
                if p["source"]!=source:continue
                existing[row["lineage"]]=True
                if row["status"]=="queued" and row["lineage"] not in pending and not s["running"]:
                    c.execute("UPDATE studio_jobs SET status='superseded',message=?,updated_at=?,finished_at=? WHERE id=?",("Production task no longer pending; inspect catalog",now(),now(),row["id"]))
                    store.event(c,row["id"],"superseded")
            for lineage,r in pending.items():
                if lineage in existing:continue
                p={"source":source,"job_id":r["id"],"work_key":r["work_key"],"phase":r.get("lane",""),"operation":r["status"]}
                p["generation_plan"]=production_info(r,p)
                t=now()
                c.execute("""INSERT INTO studio_jobs(id,lineage,attempt,project_id,project_name,title,kind,params,inputs,status,position,created_at,updated_at,message)
                    VALUES(?,?,1,?,?,?,'production',?,'[]','queued',?,?,?,?)""",
                    (lineage,lineage,e.get("project_id"),e.get("project_name") or s["name"],r["id"].replace("_"," "),encode(p),store.next_position(c),t,t,r.get("detail","")))
                store.event(c,lineage,"production_imported",r["status"])
    return snapshot

def command(store,row,out):
    p=json.loads(row["params"])
    entry=config(store.state,p["source"])
    script=(store.state/"adapters"/entry["adapter"]).resolve(strict=True)
    if not script.is_relative_to(store.state/"adapters") or script.suffix!=".py":raise ValueError("Invalid production adapter")
    if not re.fullmatch("[0-9a-f]{64}",p["work_key"]):raise ValueError("Invalid work key")
    payload=out/"production-request.json"
    payload.write_text(encode({"job_id":p["job_id"],"work_key":p["work_key"],"attempt_dir":str(out)}))
    return [sys.executable,str(script),"execute",str(payload)]

def result(store,row,out,code):
    j=row["id"]
    p=out/"production-result.json"
    if code or not p.is_file():
        store.finish(j,"interrupted","Production executor exited without a confirmed result; inspect original revision",hold=True);return
    r=json.loads(p.read_text())
    status=r.get("status")
    if status not in ("completed","failed","blocked","cancelled","superseded","interrupted"):
        raise ValueError("Invalid production execution result")
    if store.get(j)["status"]=="cancel_requested" and status=="completed":
        status="cancelled"
        r["message"]="Cancellation requested; completed production candidate preserved for inspection"
    store.finish(j,status,str(r.get("message",""))[:800],hold=status=="interrupted")
