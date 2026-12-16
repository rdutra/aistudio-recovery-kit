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
from rig_inputs import bundle,fingerprint

def config(state,source):
    matches=[e for e in entries(Path(state)) if e["id"]==source and e.get("unified") is True]
    if len(matches)!=1:raise ValueError("Production source is not registered for unified execution")
    return matches[0]

def rig_plan(store,entry,job_id):
    """Only explicitly mapped production IDs can submit authored clips."""
    from pipeline_settings import target
    if not isinstance(entry.get("project_id"),int) or not entry.get("settings_manifest"):return None
    manifest=json.loads(target(store.root,store.state,entry["project_id"]).read_text())
    if manifest.get("retry_policy",{}).get("rigged_animation_enabled") is not True:return None
    mapping=manifest.get("rig_clips",{}).get(job_id)
    if mapping is None:return None
    job=next(j for j in manifest["jobs"] if j["id"]==job_id)
    if job.get("deferred"):return None
    path=Path(mapping["clip_path"])
    if not path.is_absolute():path=store.root/path
    clip,rig,cp,rp,paths=bundle(path,[store.root/"outputs"])
    if rig["character"]!=job["character"] or clip["action"]!=job["action"] or rig["direction"]!=mapping["direction"]:
        raise ValueError("Rig mapping character/action/direction mismatch: "+job_id)
    if job.get("from_pose")!=mapping["from_pose"] or job.get("to_pose")!=mapping["to_pose"]:
        raise ValueError("Rig mapping endpoints mismatch: "+job_id)
    if bool(job.get("one_shot",False))==bool(clip["loop"]):raise ValueError("Rig mapping loop mismatch: "+job_id)
    return {"clip_path":str(cp),"fingerprint":fingerprint(paths)}

def prioritize_approvals(store):
    """Stable partition of live, eligible CPU owner approvals, under one DB transaction.

    Do not interrupt running jobs, bypass pause/holds, or prioritize corrections.
    Preserve manual ordering within the approval and ordinary-work lanes.
    """
    with store.tx() as c:
        catalogs={r["source"]:json.loads(r["snapshot"]) for r in c.execute("SELECT source,snapshot FROM production_catalog")} if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='production_catalog'").fetchone() else {}
        eligible={(source,r['id'],r.get('work_key')) for source,s in catalogs.items() for r in s.get('rows',[]) if r.get('group')=='Owner actions' and r.get('status')=='APPROVAL_PENDING'}
        rows=c.execute("SELECT id,kind,params,position FROM studio_jobs WHERE status='queued' ORDER BY position,created_at,id").fetchall()
        approvals=[];ordinary=[]
        for r in rows:
            p=json.loads(r['params'])
            (approvals if r['kind']=='production' and p.get('operation')=='APPROVAL_PENDING' and (p.get('source'),p.get('job_id'),p.get('work_key')) in eligible else ordinary).append(r['id'])
        ordered=approvals+ordinary
        if ordered!=[r['id'] for r in rows]:
            for i,j in enumerate(ordered,1):c.execute("UPDATE studio_jobs SET position=? WHERE id=?",(i,j))
            store.event(c,None,'owner_approvals_prioritized',encode(approvals))
        return len(approvals)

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
        rig_holds={r["id"] for r in s["rows"] if r.get("status")=="RIG_AUTHORING_REQUIRED"}
        for r in s["rows"]:
            key=r.get("work_key","")
            if r["group"] not in ("Queued","Owner actions") or not re.fullmatch("[0-9a-f]{64}",key):continue
            lineage=hashlib.sha256((source+":"+r["id"]+":"+key).encode()).hexdigest()
            if lineage in pending:raise ValueError("Duplicate production task")
            pending[lineage]=r
        rig_pending={}
        for r in s["rows"]:
            if r["id"] not in rig_holds:continue
            try:plan=rig_plan(store,e,r["id"])
            except (OSError,ValueError,KeyError,TypeError,StopIteration) as exc:
                r["detail"]="Rig mapping blocked: "+str(exc)[:300];continue
            if plan:
                lineage=hashlib.sha256((source+":rig:"+r["id"]+":"+plan["fingerprint"]).encode()).hexdigest()
                rig_pending[lineage]=(r,plan)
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
                rig_message="Paused by rigged animation policy; reversible when video mode returns"
                if row["status"]=="superseded" and row["message"]==rig_message and row["lineage"] in pending:
                    c.execute("UPDATE studio_jobs SET status='queued',message=?,position=?,updated_at=?,finished_at=NULL WHERE id=?",("Video mode restored",store.next_position(c),now(),row["id"]))
                    store.event(c,row["id"],"video_mode_restored")
                if row["status"]=="queued" and row["lineage"] not in pending and not s["running"]:
                    message=rig_message if p["job_id"] in rig_holds else "Production task no longer pending; inspect catalog"
                    c.execute("UPDATE studio_jobs SET status='superseded',message=?,updated_at=?,finished_at=? WHERE id=?",(message,now(),now(),row["id"]))
                    store.event(c,row["id"],"superseded")
            # Rig attempts are direct, digest-reviewed CPU candidates, never video retries.
            rig_rows=c.execute("SELECT * FROM studio_jobs WHERE kind='rig'").fetchall()
            rig_existing={}
            for rr in rig_rows:
                rp=json.loads(rr["params"])
                if rp.get("source")!=source:continue
                if rr["lineage"] not in rig_existing or rr["attempt"]>rig_existing[rr["lineage"]]["attempt"]:rig_existing[rr["lineage"]]=rr
                if rr["status"]=="queued" and rr["lineage"] not in rig_pending and not s["running"]:
                    c.execute("UPDATE studio_jobs SET status='superseded',message=?,updated_at=?,finished_at=? WHERE id=?",("Rig mapping no longer eligible; preserved inputs",now(),now(),rr["id"]))
            for lineage,(r,plan) in rig_pending.items():
                old=rig_existing.get(lineage)
                if old:
                    if old["status"]=="superseded" and old["message"]=="Rig mapping no longer eligible; preserved inputs":
                        c.execute("UPDATE studio_jobs SET status='queued',message=?,position=?,updated_at=?,finished_at=NULL WHERE id=?",("Rig mapping restored",store.next_position(c),now(),old["id"]))
                        r["detail"]="Mapped rig restored · owner review required"
                    else:r["detail"]="Mapped rig candidate: "+old["status"]+" · inspect Studio queue history"
                    continue
                params,inputs=store.snapshot(lineage,"rig",{"clip_path":plan["clip_path"]},[store.root/"outputs"])
                params.update(source=source,job_id=r["id"],fingerprint=plan["fingerprint"])
                t=now()
                c.execute("""INSERT INTO studio_jobs(id,lineage,attempt,project_id,project_name,title,kind,params,inputs,status,position,created_at,updated_at,message)
                    VALUES(?,?,1,?,?,?,'rig',?,?,'queued',?,?,?,?)""",(lineage,lineage,e["project_id"],e.get("project_name") or s["name"],r["id"].replace("_"," ")+" · rig",encode(params),encode(inputs),store.next_position(c),t,t,"Mapped production rig · owner review required"))
                store.event(c,lineage,"rig_imported",r["id"])
                r["detail"]="Mapped rig queued · owner review required"
            c.execute("UPDATE production_catalog SET snapshot=? WHERE source=?",(encode(s),source))
            for lineage,r in pending.items():
                if lineage in existing:continue
                p={"source":source,"job_id":r["id"],"work_key":r["work_key"],"phase":r.get("lane",""),"operation":r["status"]}
                p["generation_plan"]=production_info(r,p)
                t=now()
                c.execute("""INSERT INTO studio_jobs(id,lineage,attempt,project_id,project_name,title,kind,params,inputs,status,position,created_at,updated_at,message)
                    VALUES(?,?,1,?,?,?,'production',?,'[]','queued',?,?,?,?)""",
                    (lineage,lineage,e.get("project_id"),e.get("project_name") or s["name"],r["id"].replace("_"," "),encode(p),store.next_position(c),t,t,r.get("detail","")))
                store.event(c,lineage,"production_imported",r["status"])
    prioritize_approvals(store)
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
