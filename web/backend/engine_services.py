"""Local engine lifecycle; never signal processes not launched by this studio."""
from __future__ import annotations
import fcntl,json,os,signal,socket,subprocess,time
from pathlib import Path
from contextlib import contextmanager
from urllib.request import Request,urlopen

def probe(url,headers=None):
    try:
        with urlopen(Request(url,headers=headers or {}),timeout=3) as r:return json.loads(r.read(1024*1024))
    except (OSError,ValueError):return None

def settings(store):
    with store.tx() as c:
        c.execute("CREATE TABLE IF NOT EXISTS engine_preferences(engine TEXT PRIMARY KEY,enabled INTEGER NOT NULL)")
        return {r["engine"]:bool(r["enabled"]) for r in c.execute("SELECT * FROM engine_preferences")}

def enabled(store,kind):
    if kind not in ("music","sfx"):return True
    return settings(store).get(kind,True)

def set_enabled(store,kind,value):
    with store.tx() as c:
        c.execute("CREATE TABLE IF NOT EXISTS engine_preferences(engine TEXT PRIMARY KEY,enabled INTEGER NOT NULL)")
        c.execute("INSERT INTO engine_preferences VALUES(?,?) ON CONFLICT(engine) DO UPDATE SET enabled=excluded.enabled",(kind,int(value)))
        store.event(c,None,"engine_enabled" if value else "engine_disabled",kind)

def ace_stats():
    key=os.environ.get("ACE_STEP_API_KEY")
    return probe("http://127.0.0.1:8001/v1/stats",{"Authorization":"Bearer "+key} if key else {})

def idle(stats):
    if not isinstance(stats,dict):return False
    d=stats.get("data",stats)
    jobs=d.get("jobs") if isinstance(d,dict) else None
    return isinstance(jobs,dict) and all(k in jobs for k in ("queued","running")) and d.get("queue_size")==0 and jobs["queued"]==0 and jobs["running"]==0

def process_identity(pid):
    try:
        s=subprocess.check_output(["/bin/ps","-p",str(pid),"-o","lstart=","-o","command="],text=True,timeout=2).strip()
        return s or None
    except (OSError,subprocess.SubprocessError):return None

def executable(store):return store.root/"tools/ACE-Step-1.5/.venv/bin/acestep-api"
def owned(store):
    try:
        record=json.loads((store.state/"ace-service.json").read_text())
        pid=record["pid"];identity=process_identity(pid)
        # macOS framework Python may re-exec from a different interpreter path.
        # The process start time and fixed entry point/arguments remain stable.
        suffix=str(executable(store))+" --host 127.0.0.1 --port 8001 --no-init"
        if type(pid) is int and pid>1 and identity and identity[:24]==record["identity"][:24] and identity.endswith(suffix):return pid
    except (OSError,ValueError,KeyError,TypeError):pass
    return None

def port_open():
    try:
        with socket.create_connection(("127.0.0.1",8001),timeout=.3):return True
    except OSError:return False

def status(store):
    prefs=settings(store);pid=owned(store);health=probe("http://127.0.0.1:8001/health")
    audio=(store.root/"tools/mlx-audiocraft/.venv/bin/python").is_file() and (store.root/"tools/mlx-audiocraft/sfx_client.py").is_file()
    return {"music":{"installed":executable(store).is_file(),"enabled":prefs.get("music",True),"owned":bool(pid),"reachable":health is not None,"state":"running" if health is not None else "starting or stopping" if pid else "port occupied" if port_open() else "stopped","models_initialized":(health.get("data",health).get("models_initialized") if isinstance(health,dict) and isinstance(health.get("data",health),dict) else None)},
            "sfx":{"installed":audio,"enabled":prefs.get("sfx",True),"state":"on demand" if prefs.get("sfx",True) else "disabled"},
            "phosphene":{"state":"managed by Pinokio","reachable":probe("http://127.0.0.1:8198/status") is not None}}

@contextmanager
def dispatch_lease(store):
    store.state.mkdir(parents=True,exist_ok=True)
    with (store.state/"dispatch.lock").open("a+") as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError("A generation attempt is active. Pause the queue and let it drain first.")
        yield

def action(store,engine,operation):
    if engine=="sfx" and operation in ("start","stop"):
        set_enabled(store,engine,operation=="start")
        return {"message":"AudioGen enabled; loads on demand" if operation=="start" else "AudioGen disabled for new jobs; active work drains"}
    if engine!="music" or operation not in ("start","stop"):raise ValueError("Unsupported engine action")
    with dispatch_lease(store):
        # The shared scheduler also protects CLI clients outside the studio.
        lock=store.root/"tools/.gpu-job-scheduler.lock"
        lock.parent.mkdir(parents=True,exist_ok=True)
        with lock.open("a+") as f:
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise ValueError("GPU scheduler is busy; let the current job drain first")
            if operation=="start":
                if probe("http://127.0.0.1:8001/health") is not None:
                    set_enabled(store,engine,True);return {"message":"ACE-Step already reachable; music dispatch enabled"}
                if owned(store):return {"message":"ACE-Step process is already starting or stopping"}
                if port_open():raise ValueError("Port 8001 is occupied; refusing to start another service")
                exe=executable(store)
                if not exe.is_file():raise ValueError("ACE-Step is not installed; run the studio installer")
                env=os.environ.copy();env.update(ACESTEP_LM_BACKEND="mlx",ACESTEP_NO_INIT="true",TOKENIZERS_PARALLELISM="false")
                with (store.state/"ace-service.log").open("ab") as log:
                    p=subprocess.Popen([str(exe),"--host","127.0.0.1","--port","8001","--no-init"],cwd=exe.parents[2],env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                identity=None
                for _ in range(20):
                    if p.poll() is not None:break
                    identity=process_identity(p.pid)
                    if identity and str(exe) in identity:break
                    time.sleep(.05)
                if not identity:raise ValueError("ACE-Step exited during startup; inspect local service log")
                # Interpreter script invocation may briefly be in exec transition;
                # the stored identity must contain the fixed executable.
                if str(exe) not in identity:raise ValueError("Cannot verify ACE-Step process identity")
                (store.state/"ace-service.json").write_text(json.dumps({"pid":p.pid,"identity":identity}))
                set_enabled(store,engine,True)
                return {"message":"ACE-Step start requested (lazy model loading); wait for health status"}
            pid=owned(store)
            if not pid:
                if port_open():raise ValueError("ACE-Step was started outside AIStudio; stop it in its original terminal")
                set_enabled(store,engine,False);return {"message":"ACE-Step is stopped; music dispatch disabled"}
            if not idle(ace_stats()):raise ValueError("ACE-Step idle state not confirmed; do not stop during generation")
            if owned(store)!=pid:raise ValueError("Service identity changed; refresh")
            set_enabled(store,engine,False)
            os.kill(pid,signal.SIGTERM)
            return {"message":"Graceful ACE-Step stop requested; music dispatch disabled"}
