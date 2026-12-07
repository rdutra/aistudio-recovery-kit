#!/usr/bin/env python3
"""Graceful control of the P-001 controller. Never signals or cancels an in-flight GPU job."""
import argparse, contextlib, fcntl, json, os, subprocess, sys, time, uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'outputs/animation-inputs/flat-style-20261206'
RUN=BASE/'anthropos-production-20261206/unattended-v001'
@contextlib.contextmanager
def control_lock(run):
 with (run/'control-command.lock').open('a') as f:
  fcntl.flock(f,fcntl.LOCK_EX)
  yield
def running(run):
 with (run/'controller.lock').open('a') as f:
  try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);return False
  except BlockingIOError:return True
def state(run):
 p=run/'status.json';return json.loads(p.read_text()) if p.exists() else {'jobs':{}}
def status(run):
 d=state(run); active=running(run);stop=(run/'STOP').exists();pending=(run/'resume-request').exists()
 current=[(k,v.get('status')) for k,v in d['jobs'].items() if v.get('status') in ('RENDERING','TERRA_REVIEW','POSE_RENDERING','TERRA_POSE_REVIEW','CORRECTIVE_RETRY')]
 print('Controller:', 'PAUSING (finish active job)' if active and stop else 'RUNNING' if active else 'PAUSED' if stop else d['jobs'].get('_controller',{}).get('status','NOT_STARTED'))
 print('Resume scheduled:',pending)
 print('Active' if active else 'Last recorded in-flight',current)
 print('H3 attempts:',d.get('h3_attempts',0),'Pose attempts:',d.get('pose_attempts',0))
def pause(run):
 with control_lock(run):
  (run/'resume-request').unlink(missing_ok=True)
  (run/'STOP').write_text('operator-pause\n')
 print('Pause requested. Active generation and QA may finish. No new render will start.')
def schedule(run,reload=False):
 with control_lock(run):
  active=running(run)
  if active and not (run/'STOP').exists() and not reload:
   print('Already running.');return
  if reload:(run/'STOP').write_text('operator-reload\n')
  token=uuid.uuid4().hex
  (run/'resume-request').write_text(token)
  with (run/'control.log').open('a') as log:
   worker=subprocess.Popen(['/usr/bin/caffeinate','-i',sys.executable,__file__,'_worker',token],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
  print('Resume scheduled at safe boundary; worker PID',worker.pid)
def worker(run,token):
 while True:
  with control_lock(run):
   p=run/'resume-request'
   if not p.exists() or p.read_text()!=token:return
   if not running(run):
    old=state(run)['jobs'].get('_controller',{}).get('status')
    if old not in (None,'STOPPED','FINISHED_CANDIDATES','WAITING_FOR_EXISTING_BATCHES'):
     print('Refusing automatic restart: last controller did not exit cleanly:',old,flush=True);p.unlink();return
    (run/'STOP').unlink(missing_ok=True)
    with (run/'controller.log').open('a') as log:
     child=subprocess.Popen(['/usr/bin/caffeinate','-i',sys.executable,str(ROOT/'tools/game-animation/unattended_anthropos.py'),'--base',str(BASE)],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    (run/'launcher.pid').write_text(str(child.pid)+'\n')
    # Keep command lock until controller lock is observed; prevents concurrent launch.
    for i in range(100):
     if running(run) or child.poll() is not None:break
     time.sleep(.1)
    p.unlink(missing_ok=True)
    print('Controller launch PID',child.pid,'lock acquired',running(run),flush=True);return
  time.sleep(5)
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['pause','resume','reload','status','review','_worker']);p.add_argument('token',nargs='?');a=p.parse_args()
 if a.command=='status':status(RUN)
 elif a.command=='pause':pause(RUN)
 elif a.command=='resume':schedule(RUN)
 elif a.command=='reload':schedule(RUN,True)
 elif a.command=='review':
  from build_animation_review import build
  subprocess.run(['/usr/bin/open',str(build(BASE))],check=True)
 else:worker(RUN,a.token)
if __name__=='__main__':main()
