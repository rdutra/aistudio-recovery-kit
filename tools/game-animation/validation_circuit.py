"""Persistent project-local validator circuit; caller holds production lease.

The catalog is read-only. Only the executing controller or explicit bootstrap
mutates the circuit. Open circuits admit one saved-asset probe after cooldown.
"""
import datetime as dt,json,os,re,uuid
from pathlib import Path
VERSION='validation-circuit-v1'

class ProviderWait(RuntimeError):
 def __init__(self,message,pending=None):super().__init__(message);self.pending=pending or {}

def utcnow():return dt.datetime.now(dt.timezone.utc)
def read(run):
 p=Path(run)/'validation-circuit.json'
 if not p.exists():return {'mode':'closed','failures':0,'epoch':'initial','probe_seq':0}
 return json.loads(p.read_text())
def write(run,s):
 p=Path(run)/'validation-circuit.json';t=p.with_suffix('.tmp');t.write_text(json.dumps(s,indent=2)+'\n');os.replace(t,p)
def enabled(manifest):return manifest.get('retry_policy',{}).get('validation_circuit_breaker') is True

def provider_error(exc):
 text=str(exc).lower()
 return any(x in text for x in ('codex cli failed','codex provider timed out','codex did not return schema-conforming','codex cli is not authenticated','codex cli executable not found','codex cli status failed','usage limit','rate limit','rate_limit','quota','credits exhausted','insufficient_quota','service unavailable','connection reset','provider unavailable','provider is not available'))

def due(s,now=None):
 if s.get('mode')!='open':return True
 try:return (now or utcnow())>=dt.datetime.fromisoformat(s['next_probe_at'])
 except (KeyError,ValueError,TypeError):return False

def failure(run,reason,now=None,bootstrap=False):
 now=now or utcnow();s=read(run);was_open=s['mode']=='open';s['failures']=max(6 if bootstrap else 0,s.get('failures',0)+1);s['last_error']=str(reason)[:1500];s['last_failure_at']=now.isoformat()
 if not was_open and s['failures']==1:s['epoch']=uuid.uuid4().hex
 quota=bool(re.search(r'usage limit|rate.limit|quota|credits exhausted|insufficient_quota',str(reason),re.I))
 if bootstrap or quota or was_open or s['failures']>=2:
  if not was_open:s['epoch']=uuid.uuid4().hex;s['opened_at']=now.isoformat()
  s['mode']='open';s['probe_seq']=s.get('probe_seq',0)+1;s['next_probe_at']=(now+dt.timedelta(minutes=15)).isoformat()
 write(run,s);return s

def success(run):
 s=read(run)
 if s.get('mode')=='open' or s.get('failures'):
  s.update(mode='closed',failures=0,recovered_at=utcnow().isoformat(),next_probe_at=None);write(run,s)

def call(run,fn,*args,pending=None,**kwargs):
 s=read(run)
 if not due(s):raise ProviderWait('Tera unavailable; validation saved until '+str(s.get('next_probe_at')),pending)
 try:result=fn(*args,**kwargs)
 except Exception as exc:
  if not provider_error(exc):raise
  failure(run,exc);raise ProviderWait(str(exc),pending) from exc
 success(run);return result

def backlog(v):
 if v.get('status') not in ('BLOCKED','POSE_REVIEW_REQUIRED','REVIEW_REQUIRED','VALIDATION_BACKLOG'):return False
 if not (v.get('validation_pending') or provider_error(v.get('reason',''))):return False
 if v.get('automatic_retry_cancelled'):return False
 rev=Path(v.get('revision') or '/nonexistent');folder=Path(v.get('folder') or '/nonexistent')
 return (rev/'generation-manifest.json').is_file() or (folder/'candidate.png').is_file()

def probe_plan(job,v,state,manifest,review_id):
 rec=state.get('terra_auto_retries',{}).get(job['id'],{});count=int(rec.get('count',0));pose=job['id'].endswith('_pose')
 return {'count':count+1,'review_id':review_id,'engine':'cpu','review_only':not pose,'resume_pose':pose,'validation_probe':True,'evidence':None,'pose':pose,'limit':5,'delay':900,'ltx_failures':int(rec.get('ltx_failures',0)),'key':[VERSION,job['id'],review_id,str(v.get('revision') or v.get('folder')),count+1]}

HEALTH_ID='tera_service_health_probe'
HEALTH_VERSION='tera-service-health-v1'

def health_plan(manifest,breaker,backlog_count,allowance):
 """A service check is not an animation revision or an approval."""
 if not manifest.get('retry_policy',{}).get('independent_tera_health_probe'):return None
 if not breaker or breaker.get('mode')!='open' or backlog_count or not due(breaker):return None
 if allowance is None or allowance['remaining']<=0:return None
 return [HEALTH_VERSION,breaker['epoch'],breaker.get('probe_seq',0),allowance['epoch']]

def offline_render_slots(manifest,breaker,backlog_count,allowance=None):
 if not breaker or breaker.get('mode')!='open':return 0
 limit=max(0,min(5,int(manifest.get('retry_policy',{}).get('offline_animation_backlog_limit',0))))
 if not limit or (allowance is not None and allowance['remaining']<=0):return 0
 # A due probe takes precedence; staging occurs during cooldown only.
 if due(breaker):return 0
 attempts=breaker.get('offline_attempts',0) if breaker.get('offline_round')==breaker.get('probe_seq',0) else 0
 return max(0,min(limit-backlog_count,limit-attempts))

def offline_render_eligible(row,job,plan,v):
 if row.get('group')!='Queued' or not plan or plan.get('engine') not in ('ltx','h3'):return False
 if job.get('deferred') or job.get('pose_art_hold') or job.get('manual_pose_pair') or job.get('kind') in ('ambient','existing_family','native_mirror','character_design'):return False
 if plan.get('pose') or plan.get('review_only') or plan.get('evidence') or plan.get('historical_recovery') or plan.get('validation_probe'):return False
 return not (v.get('automatic_retry_cancelled') or v.get('owner_visual_approval') or backlog(v) or v.get('status')=='TERA_REVISION_BUDGET')

def reserve_offline(run,manifest,backlog_count,allowance):
 """Called under the same controller lease as all production execution."""
 s=read(run)
 if not offline_render_slots(manifest,s,backlog_count,allowance):raise ValueError('Offline staging slot no longer available')
 n=s.get('offline_attempts',0) if s.get('offline_round')==s.get('probe_seq',0) else 0
 s.update(offline_round=s.get('probe_seq',0),offline_attempts=n+1);write(run,s)
