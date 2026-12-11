"""Local project bridge. Orders pending work within dependency-safe phases."""
import json,hashlib,fcntl,os,tempfile,subprocess
from pathlib import Path

def control_path(d):return Path(d)/'unattended-v001/studio-queue-control.json'
def read_control(d):
 p=control_path(d)
 return json.loads(p.read_text()) if p.exists() else {'held':[],'order':{}}
def held(d,j):return j in read_control(d).get('held',[])
def ordered(d,items,lane,key=lambda x:x['id']):
 order=read_control(d).get('order',{}).get(lane,[])
 rank={j:i for i,j in enumerate(order)}
 return sorted(items,key=lambda x:rank.get(key(x),len(rank)))
def owner_order(d,items):
 return ordered(d,[x for x in items if x[1]['decision']=='VISUAL_APPROVED'],'owner-approval',lambda x:x[0])+ordered(d,[x for x in items if x[1]['decision']!='VISUAL_APPROVED'],'owner-correction',lambda x:x[0])
def lane_for(j,r,pre):
 if r['group']=='Owner actions':return 'owner-approval' if r['status']=='APPROVAL_PENDING' else 'owner-correction'
 if r['group']!='Queued':return ''
 if j['id'] in pre:return ''
 if j['id'].endswith('_pose'):return 'pose'
 if 'spec' in j:return 'animation-spec'
 # Other stages retain their original priorities and dependency rules.
 return ''
def snapshot_token(q):
 return hashlib.sha256(json.dumps([(r["id"],r["group"],r["status"],r.get("lane"),r.get("actions"),r.get("detail"),r.get("provider_job_id")) for r in q["rows"]],sort_keys=True).encode()).hexdigest()
def overlay(d,q,m):
 controls=read_control(d);jobs={j['id']:j for j in m['jobs']};pre=set(m.get('pre_owner_jobs',[]))
 rows=q['rows']
 for r in rows:
  j=jobs[r['id']];r['lane']=lane_for(j,r,pre);r['actions']=[]
  if r['id'] in controls.get('held',[]) and r['group'] in ('Queued','Owner actions','Blocked / failed','Review / validation'):
   r['detail']='Held from '+r['status']+' · '+r.get('detail','');r.update(group='Studio held',status='STUDIO_HELD',actions=['release'])
  elif r['group'] in ('Queued','Owner actions'):
   r['actions']=['hold']+(['reorder'] if r['lane'] else [])
 # Preserve phase/group positions; replace only members of a lane.
 for lane in ('owner-approval','owner-correction','pose','animation-spec'):
  idx=[i for i,r in enumerate(rows) if r['lane']==lane and 'reorder' in r['actions']]
  ordered_rows=ordered(d,[rows[i] for i in idx],lane)
  for i,r in zip(idx,ordered_rows):rows[i]=r
 q['counts']={}
 for r in rows:q['counts'][r['group']]=q['counts'].get(r['group'],0)+1
 q['token']=snapshot_token(q)
 return q
def write_control(d,c):
 p=control_path(d)
 with tempfile.NamedTemporaryFile('w',dir=p.parent,delete=False) as f:
  json.dump(c,f,indent=2);f.write('\n');temp=f.name
 os.replace(temp,p)
def apply(d,payload,snapshot,ctl):
 action=payload['action'];run=Path(d)/'unattended-v001'
 with (run/'studio-control.lock').open('a+') as f:
  fcntl.flock(f,fcntl.LOCK_EX)
  q=snapshot();rows={r['id']:r for r in q['rows']}
  if action in ('pause','resume'):
   ctl(action);return {'ok':True,'message':'Pause requested at safe boundary' if action=='pause' else 'Resume requested; dispatch gate will serialize execution'}
  if q['token']!=payload.get('token'):raise ValueError('Queue changed; refresh and retry')
  c=read_control(d)
  if action=='reorder':
   jid=payload.get('job_id');target=payload.get('target_id');a=rows.get(jid,{});b=rows.get(target,{})
   if 'reorder' not in a.get('actions',[]) or 'reorder' not in b.get('actions',[]) or a.get('lane')!=b.get('lane') or jid==target:raise ValueError('Only jobs in the same scheduling phase may be reordered')
   lane=a['lane'];ids=[r['id'] for r in q['rows'] if r['lane']==lane and 'reorder' in r['actions']]
   i=ids.index(jid);k=ids.index(target);ids.pop(i);ids.insert(k,jid);c.setdefault('order',{})[lane]=ids
  elif action in ('hold','release'):
   jid=payload.get('job_id');r=rows.get(jid,{})
   if action not in r.get('actions',[]):raise ValueError('Job is no longer eligible for this action')
   ids=set(c.get('held',[]))
   if action=='hold':ids.add(jid)
   else:ids.discard(jid)
   c['held']=sorted(ids)
  else:raise ValueError('Unsupported action')
  write_control(d,c)
  # A running old or new controller adopts order safely at its next reload.
  # Do not resume a deliberately paused controller or override a resource hold.
  if q['running'] and q['mode']=='RUNNING':ctl('reload')
  return {'ok':True,'message':'Saved; running controller adopts the change at a safe boundary' if q['running'] else 'Saved for next controller resume'}
