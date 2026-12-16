"""Read-only queue engine/asset classification. Never changes dispatch policy."""
from pathlib import Path
import json

ENGINES={"rig":"Rigged animation · CPU","chatgpt_image":"ChatGPT Image Generation","ltx":"LTX 2.5","h3":"Hailuo H3","flux":"FLUX 3 Klein","ace":"ACE-Step","audiogen":"AudioGen","cpu":"CPU / validation","unknown":"Engine unconfirmed"}
TYPES={"animation":"Animation","pose":"Pose image","image":"Image","video":"Video","music":"Music","sfx":"Sound effect","validation":"Validation","production":"Production task","ambient":"Ambient effect"}

def info(engine,kind,certainty="planned"):
    engine=engine if engine in ENGINES else "unknown"
    kind=kind if kind in TYPES else "production"
    return {"engine":engine,"engine_label":ENGINES[engine],"asset_type":kind,"asset_label":TYPES[kind],"certainty":certainty if engine!="unknown" else "unconfirmed"}

def production_info(row,params,active=False):
    # Actual engine from source is meaningful only for a currently active
    # source row, never for a new correction of a previously rendered asset.
    kind=row.get("asset_type")
    planned=row.get("planned_engine") or row.get("generation_engine")
    if params.get("operation")=="APPROVAL_PENDING":
        return info("cpu","validation")
    if kind=="pose" or params.get("phase")=="pose":
        return info(planned if planned in ("flux","chatgpt_image") else "flux","pose","reported" if active and row.get("group")=="Active" else "planned")
    if active and row.get("group")=="Active" and row.get("actual_engine") in ("ltx","h3"):
        return info(row["actual_engine"],kind or "animation","reported")
    if planned in ("ltx","h3","flux","cpu","chatgpt_image"):
        return info(planned,kind or ("animation" if planned in ("ltx","h3") else "production"))
    return info("unknown",kind or "production")

def direct_info(job):
    kind=job["kind"];p=job.get("params") or {}
    if kind in ("rig","rig_import"):return info("rig","animation","reported" if kind=="rig_import" else "planned")
    if kind=="image":return info("flux","image")
    if kind=="music":return info("ace","music")
    if kind=="sfx":return info("audiogen","sfx")
    if kind=="video":return info("h3" if p.get("mode")=="keyframe" else "ltx","video")
    if kind=="animation":
        try:
            path=Path(p["spec_path"])
            if path.stat().st_size>1024*1024:raise ValueError("Oversize spec")
            g=json.loads(path.read_text())["generation"]
            return info(g.get("engine","ltx"),"animation")
        except (OSError,KeyError,TypeError,ValueError):return info("unknown","animation")
    return info("unknown","production")

def enrich(store,data):
    # Read a fresh catalog for pending/active production work. If unavailable,
    # use the persisted snapshot only as a last-known plan, not live telemetry.
    lookup={}
    if any(j["kind"]=="production" and j["status"] in ("queued","running","cancel_requested") for j in data["jobs"]):
        from external_queues import snapshots
        snap=snapshots(store.state)
        for s in snap.get("sources",[]):
            if s.get("reachable"):
                for r in s["rows"]:lookup[(s["id"],r["id"])]=(r,True)
        with store.tx() as c:
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='production_catalog'").fetchone():
                for s in c.execute("SELECT source,snapshot FROM production_catalog"):
                    try:
                        for r in json.loads(s["snapshot"])["rows"]:
                            lookup.setdefault((s["source"],r["id"]),(r,False))
                    except (KeyError,TypeError,ValueError):pass
    for j in data["jobs"]:
        p=j.get("params") or {}
        if j["kind"]!="production":
            j["generation"]=direct_info(j);continue
        meta=p.get("generation_plan")
        g=meta if isinstance(meta,dict) else info("unknown","production")
        if j["status"] in ("queued","running","cancel_requested"):
            r,live=lookup.get((p.get("source"),p.get("job_id")),({},False))
            # Match queued work identity; never borrow another revision's plan.
            if r and (r.get("work_key")==p.get("work_key") or (j["status"]!="queued" and live and r.get("group")=="Active")):
                g=production_info(r,p,j["status"]!="queued" and live)
                if not live and g["certainty"]!="unconfirmed":g={**g,"certainty":"last-known plan"}
            elif p.get("phase")=="pose" or p.get("operation")=="APPROVAL_PENDING":
                g=production_info({},p)
        j["generation"]=g
    return data
