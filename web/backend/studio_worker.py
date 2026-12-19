"""Single, separate studio worker. Never kills an unowned provider job."""
from __future__ import annotations
import fcntl
import json
import os
import re
import shutil
import signal
import sys
import subprocess
import time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import URLError
from studio_jobs import Store, sha, MEDIA
from external_queues import dispatch_hold
import production_dispatch
import engine_services

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/game-animation"))
from generation_policy import memory_safe

STATE=Path(os.environ.get("AISTUDIO_STATE_DIR",str(ROOT/".studio"))).resolve()
PH="http://127.0.0.1:8198"
ACE="http://127.0.0.1:8001"
STOP=False
TERMINAL={"done","failed","cancelled","stopped","error"}

def request(url,data=None,headers=None):
    try:
        with urlopen(Request(url,data=data,headers=headers or {}),timeout=6) as r:
            raw=r.read(8*1024*1024)
            return json.loads(raw)
    except (OSError,ValueError):return None

def ph_state():return request(PH+"/status")
def scheduler_free(root):
    p=root/"tools/.gpu-job-scheduler.lock"
    try:
        with p.open("rb") as f:
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return False
            fcntl.flock(f,fcntl.LOCK_UN);return True
    except FileNotFoundError:return True
    except OSError:return False

def ace_state():
    key=os.environ.get("ACE_STEP_API_KEY")
    try:
        with urlopen(Request(ACE+"/v1/stats",headers={"Authorization":"Bearer "+key} if key else {}),timeout=6) as r:
            return json.loads(r.read(1024*1024))
    except URLError as e:
        return None if isinstance(e.reason,ConnectionRefusedError) else {}
    except (OSError,ValueError):return {}

def ace_busy(stats):
    if not isinstance(stats,dict):return None
    d=stats.get("data",stats)
    if not isinstance(d,dict):return None
    jobs=d.get("jobs")
    if not isinstance(jobs,dict) or "queue_size" not in d:return None
    # Server job store includes queued/running states as counters.
    if not any(k in jobs for k in ("queued","running","pending","processing")):return None
    return bool(d["queue_size"] or any(jobs.get(k,0) for k in ("queued","running","pending","processing")))

def gate(store,row):
    if row["kind"]=="animation" and row["project_id"] is not None:
        from pipeline_settings import read
        try:rigged=read(store.root,store.state,row["project_id"])["rigged_animation_enabled"]
        except LookupError:rigged=False
        except (OSError,ValueError):return "Waiting for project animation policy"
        if rigged:return "Rigged animation mode: cancel or move this older video animation job"
    if not engine_services.enabled(store,row["kind"]):return "Engine disabled; enable it in Tools or move another job to the front"
    external=dispatch_hold(store.state)
    if external:return external
    if shutil.disk_usage(store.root).free<30*2**30:return "Disk reserve below 30 GiB"
    if not scheduler_free(store.root):return "Waiting for the shared GPU scheduler"
    if row["kind"]=="rig":
        params=json.loads(row["params"])
        if params.get("source"):
            try:plan=production_dispatch.rig_plan(store,production_dispatch.config(store.state,params["source"]),params["job_id"])
            except (OSError,ValueError,KeyError,TypeError,StopIteration):return "Waiting for valid production rig mapping"
            if not plan or plan["fingerprint"]!=params["fingerprint"]:return "Rig mapping changed; waiting for queue reconciliation"
        try:level=int(subprocess.check_output(["/usr/sbin/sysctl","-n","kern.memorystatus_vm_pressure_level"],text=True,timeout=3).strip())
        except (OSError,ValueError,subprocess.SubprocessError):return "Waiting for native memory pressure telemetry"
        return None if level==1 else "Waiting for normal native memory pressure"
    state=ph_state()
    if not isinstance(state,dict):return "Waiting for Phosphene telemetry (required to confirm GPU safety)"
    gpu=state.get("gpu") or {};mem=state.get("memory") or {}
    if state.get("paused"):return "Phosphene is paused; resume the engine separately"
    if state.get("current") or state.get("queue") or gpu.get("busy"):return "Waiting for existing Phosphene work"
    if not memory_safe(mem):return "Waiting for safe unified memory telemetry"
    # ACE may be offline; refuse to run music if unavailable. Other clients
    # retain their own checks, and all managed work shares the scheduler.
    a=ace_state()
    b=ace_busy(a)
    if b is True:return "Waiting for existing ACE-Step work"
    if row["kind"]=="music" and b is not False:return "Waiting for ACE-Step idle confirmation"
    if a is not None and b is None:return "Waiting for valid ACE-Step queue telemetry"
    return None

def build_command(store,row,out):
    root=store.root; tools=root/"tools"
    p=json.loads(row["params"]);kind=row["kind"]
    env=os.environ.copy()
    env.pop("AISTUDIO_ART_DIRECTION",None)
    env["PHOSPHENE_URL"]=PH
    env["PHOSPHENE_OUTPUT_DIR"]=str(out)
    env["PHOSPHENE_JOB_RECEIPT"]=str(out/"phosphene-job-receipt.json")
    env["ACE_STEP_API_URL"]=ACE
    # Do not allow caller-supplied commands or arbitrary environment overrides.
    def python(tool):return str(tools/tool/".venv/bin/python")
    def scheduler(py,cmd):return [py,str(tools/"gpu-job-scheduler/gpu_job_scheduler.py"),"--wait-timeout","0","--",*cmd]
    py=python("phosphene-client")
    if kind=="production":
        import art_direction
        with store.tx() as c:
            _,project=store.allowed_roots(c,row["project_id"])
            direction=art_direction.selection(c,store,project)
        if direction:
            env["AISTUDIO_ART_DIRECTION"]=json.dumps(direction)
            (out/"art-direction.json").write_text(json.dumps(direction,indent=2))
        return production_dispatch.command(store,row,out),env
    if kind=="rig":return [python("sprite-processor"),str(tools/"rig-animation/render_rig_animation.py"),p["clip_path"],"--output-root",str(out)],env
    if kind=="image":
        import art_direction
        direction=p.get("art_direction")
        style_ref=((direction or {}).get("reference") or {})
        explicit=p.get("reference")
        style_used=bool(style_ref) and (not explicit or any(
            x.get("path")==explicit and x.get("sha256")==style_ref.get("sha256")
            for x in json.loads(row["inputs"])))
        import image_prompt_template
        subject=image_prompt_template.compose(p["prompt"],p.get("prompt_template"))
        (out/"prompt.txt").write_text(art_direction.prompt(subject,direction,style_used,p.get("render_finish") or "project"))
        if p.get("prompt_template"):(out/"prompt-template.json").write_text(json.dumps(p["prompt_template"],indent=2))
        if direction:(out/"art-direction.json").write_text(json.dumps(direction,indent=2))
        cmd=[py,str(tools/"phosphene-client/phosphene_image_client.py"),"--prompt-file",str(out/"prompt.txt"),"--output",str(out/"candidate.png"),"--seed",str(p["seed"]),"--aspect",p["aspect"],"--preset",p.get("preset") or "flux3_distilled_q4"]
        reference=p.get("reference") or ((direction or {}).get("reference") or {}).get("path")
        if reference:cmd+=["--reference",reference]
        return scheduler(py,cmd),env
    if kind=="video":
        cmd=[py,str(tools/"phosphene-client/phosphene_client.py"),"--engine","h3" if p["mode"]=="keyframe" else "ltx","--mode",p["mode"],"--prompt="+p["prompt"],"--duration",str(p["duration"]),"--width",str(p["width"]),"--height",str(p["height"]),"--quality",p["quality"],"--h3-quality",p["h3_quality"],"--h3-length",p["h3_length"],"--seed",str(p["seed"]),"--job-timeout","7200","--output-name",row["id"]]
        for k in ("image","start_image","end_image"):
            if p.get(k):cmd+=["--"+k.replace("_","-"),p[k]]
        return scheduler(py,cmd),env
    if kind=="animation":
        return [python("sprite-processor"),str(tools/"game-animation/generate_game_animation.py"),p["spec_path"],"--output-root",str(out),"--gpu-wait-timeout","0"],env
    if kind=="music":
        py=python("ace-step-client")
        cmd=[str(tools/"ace-step-client/.venv/bin/ace-step"),"--prompt="+p["prompt"],"--duration",str(p["duration"]),"--output-name","candidate","--output-dir",str(out),"--api-url",ACE,"--max-wait","7200"]
        return scheduler(py,cmd),env
    if kind=="sfx":
        py=python("mlx-audiocraft")
        return [py,str(tools/"mlx-audiocraft/sfx_client.py"),"--prompt="+p["prompt"],"--duration",str(p["duration"]),"--output-name","candidate","--output-dir",str(out),"--format","wav","--wait-timeout","0"],env
    raise ValueError("Unknown generation kind")

def receipt_id(out):
    for p in sorted([*out.rglob("phosphene-job-receipt.json"),*out.rglob("phosphene-job.json")]):
        try:
            j=json.loads(p.read_text()).get("job_id")
            if isinstance(j,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",j):return j
        except (OSError,ValueError):pass
    return None

def provider_state(j,state):
    if not j or not isinstance(state,dict):return "unknown"
    current=state.get("current") or {}
    if current.get("id")==j:return "current"
    if any(x.get("id")==j for x in state.get("queue") or []):return "queued"
    if any(x.get("id")==j and x.get("status") in TERMINAL for x in state.get("history") or []):return "terminal"
    return "unknown"

def cancel_provider(j):
    state=ph_state()
    phase=provider_state(j,state)
    if phase=="queued":request(PH+"/queue/remove",urlencode({"id":j}).encode(),{"Content-Type":"application/x-www-form-urlencoded"})
    elif phase=="current":request(PH+"/stop?"+urlencode({"id":j}),b"")
    return phase

def safe_result(store,row,out,code):
    kind=row["kind"]; j=row["id"]
    if kind=="production":return production_dispatch.result(store,row,out,code)
    current=store.get(j)
    cancelled=current["status"]=="cancel_requested"
    if code!=0:
        if kind in ("image","video","animation"):
            rid=receipt_id(out)
            phase=provider_state(rid,ph_state()) if rid else "unknown"
            if phase!="terminal":
                # A missing/ambiguous receipt after a failed submit is not proof
                # that no render happened. Require explicit recovery inspection.
                store.finish(j,"interrupted","Provider completion could not be confirmed; inspect engine and logs before resuming",hold=True)
                return
            if cancelled:
                store.finish(j,"cancelled","Provider terminal state confirmed; partial artifacts retained");return
        elif kind=="music":
            store.finish(j,"interrupted","ACE-Step attempt failed; server completion is unverified. Inspect engine before resuming",hold=True);return
        elif cancelled:
            store.finish(j,"cancelled","Local audio process exited; partial artifacts retained");return
        store.finish(j,"failed",f"Generator exited with code {code}; see attempt log");return
    items,digest=store.inventory(j)
    media=[a for a in items if Path(a["path"]).suffix.lower() in MEDIA]
    if not media:store.finish(j,"failed","Generator exited without media");return
    qa=None
    if kind=="rig":
        reports=list(out.rglob("qc_report.json"))
        if len(reports)!=1:store.finish(j,"failed","Missing or ambiguous rig QC report");return
        qa=json.loads(reports[0].read_text()).get("technical_status")
        if qa!="PASS":store.finish(j,"failed","Rig QC did not pass",items,digest,qa or "BLOCKED");return
    if kind=="animation":
        reports=list(out.rglob("generation-manifest.json"))
        if len(reports)!=1:store.finish(j,"failed","Missing or ambiguous animation generation manifest");return
        qa=json.loads(reports[0].read_text()).get("qa_status")
        if qa not in ("PASS","WARN"):
            store.finish(j,"failed","Technical QC did not pass; candidate retained",items,digest,qa or "BLOCKED");return
    store.finish(j,"review","Candidate ready for human review; not published",items,digest,qa)

def run_attempt(store,row,lockfd,dispatchfd=None):
    j=row["id"];out=store.output_dir(j)
    launched=False;proc=None
    try:
        for item in json.loads(row["inputs"]):
            p=Path(item["path"])
            if not p.is_file() or sha(p)!=item["sha256"]:raise ValueError("Immutable input snapshot changed or missing")
        out.mkdir(parents=True,exist_ok=False)
        cmd,env=build_command(store,row,out)
        if store.get(j)["status"]=="cancel_requested":
            store.finish(j,"cancelled","Cancelled before launching generator");return
        # Passing worker lock to child prevents a replacement worker from
        # claiming work while an orphaned direct child is still alive.
        with (out/"attempt.log").open("xb") as log:
            proc=subprocess.Popen(cmd,cwd=store.root,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True,pass_fds=(lockfd,) if dispatchfd is None else (lockfd,dispatchfd))
            launched=True;last_cancel=0
            while proc.poll() is None:
                current=store.get(j)
                if current["status"]=="cancel_requested":
                    if row["kind"]=="production":
                        (out/"cancel-request").touch()
                        store.heartbeat("Production cancellation requested; waiting for safe boundary")
                    elif row["kind"] in ("image","video","animation"):
                        rid=receipt_id(out)
                        if rid and time.monotonic()-last_cancel>=12:
                            cancel_provider(rid);last_cancel=time.monotonic()
                        store.heartbeat("Cancellation requested: waiting for owned Phosphene job to stop")
                    else:
                        store.heartbeat("Cancellation requested: active audio operation must drain safely")
                else:store.heartbeat("Running "+row["title"])
                time.sleep(2)
        safe_result(store,row,out,proc.returncode)
    except Exception as exc:
        # Keep the worker occupied until its direct child exits; a DB or polling
        # exception must not silently orphan running work.
        if proc is not None and proc.poll() is None:proc.wait()
        store.finish(j,"interrupted" if launched else "failed",str(exc)[:400],hold=launched)

def main():
    global STOP
    store=Store(ROOT,STATE);STATE.mkdir(parents=True,exist_ok=True)
    def stop(signum,frame):
        global STOP;STOP=True
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    with (STATE/"worker.lock").open("a+") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit("Another studio worker or orphaned direct child holds the lock")
        store.recover()
        try:
            last_sync=0
            while not STOP:
                if time.monotonic()-last_sync>=10:
                    try:production_dispatch.sync(store);last_sync=time.monotonic()
                    except Exception as exc:store.heartbeat("Production sync held: "+str(exc)[:300]);time.sleep(5);continue
                row=store.peek()
                if row is None:store.heartbeat("Paused or queue empty");time.sleep(2);continue
                with (STATE/"dispatch.lock").open("a+") as dispatch:
                    try:fcntl.flock(dispatch,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:store.heartbeat("Waiting for external production dispatch lease");time.sleep(3);continue
                    reason=gate(store,row)
                    if reason:store.heartbeat(reason);time.sleep(3);continue
                    if STOP:break
                    claimed=store.claim(row["id"])
                    if claimed:run_attempt(store,claimed,lock.fileno(),dispatch.fileno())
        finally:store.heartbeat("Worker stopped")

if __name__=="__main__":main()
