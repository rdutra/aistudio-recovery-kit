"""Persistent request-count budget, not a credit/price estimator.
Reservations occur immediately before actual Terra inference; transport errors
are counted conservatively. A rolling hourly cap is separate from the lifetime
revision cap. No budget wait is an artistic rejection.
"""
import contextlib,datetime as dt,fcntl,hashlib,json,os,time,uuid
from pathlib import Path
VERSION='tera-budget-v1'
class BudgetWait(RuntimeError):
 def __init__(self,message,kind='hourly',revision=None,pending=None):
  super().__init__(message);self.kind=kind;self.revision=revision;self.pending=pending or {}

def enabled(m):return m.get('retry_policy',{}).get('tera_request_budget',{}).get('enabled') is True

def limits(m):
 p=m.get('retry_policy',{}).get('tera_request_budget',{});return max(1,int(p.get('per_hour',8))),max(1,int(p.get('per_revision',2)))

def read(run):
 p=Path(run)/'tera-budget.json'
 if not p.exists():return {'version':VERSION,'epoch':'initial','requests':[]}
 return json.loads(p.read_text())

def write(run,s):
 p=Path(run)/'tera-budget.json';t=p.with_suffix('.tmp');t.write_text(json.dumps(s,indent=2)+'\n');os.replace(t,p)

@contextlib.contextmanager
def lock(run):
 with (Path(run)/'tera-budget.lock').open('a+') as f:
  fcntl.flock(f,fcntl.LOCK_EX);yield

def key(p):return str(Path(p).resolve()) if p else None

def snapshot(run,m,now=None):
 t=time.time() if now is None else now;s=read(run);h,r=limits(m);recent=sorted(x['at'] for x in s['requests'] if x['at']>t-3600);counts={}
 for x in s['requests']:
  if x.get('revision'):counts[x['revision']]=counts.get(x['revision'],0)+1
 wait=recent[len(recent)-h]+3600 if len(recent)>=h else None
 return {'enabled':True,'per_hour':h,'per_revision':r,'used_last_hour':len(recent),'remaining':max(0,h-len(recent)),'next_slot_at':dt.datetime.fromtimestamp(wait,dt.timezone.utc).isoformat() if wait else None,'epoch':s['epoch'],'revision_counts':counts,'total_recorded':len(s['requests'])}

def reserve(run,m,revision,pending=None,now=None):
 revision=key(revision);t=time.time() if now is None else now
 if not revision:raise BudgetWait('Tera budget requires an exact revision identity','revision',revision,pending)
 with lock(run):
  status=snapshot(run,m,t);s=read(run)
  if status['revision_counts'].get(revision,0)>=status['per_revision']:raise BudgetWait('Tera revision request limit reached; preserve artifact for local recovery or explicit review','revision',revision,pending)
  if status['remaining']<=0:raise BudgetWait('Tera hourly request budget exhausted; next slot '+str(status['next_slot_at']),'hourly',revision,pending)
  s['requests'].append({'id':uuid.uuid4().hex,'at':t,'revision':revision,'source':'live_reservation'})
  if status['remaining']==1:s['epoch']=uuid.uuid4().hex
  write(run,s)

def revision_path(v):
 p=Path(v.get('revision') or '/nonexistent')
 if (p/'generation-manifest.json').is_file():return key(p)
 p=Path(v.get('folder') or '/nonexistent')
 if (p/'candidate.png').is_file():return key(p)
 return None

def fingerprint(req,path,recorded=None):
 """Exact content + spec + sampling policy; path names are not evidence."""
 d=dict(req);d.pop('asset_id',None) # same immutable revision supplied by caller
 for k in ('references','assets'):
  items=[]
  for x in d.get(k,[]):
   y=dict(x);p=Path(y.pop('path'));p=(p if p.is_absolute() else Path(path).parent/p).resolve();h=hashlib.sha256(p.read_bytes()).hexdigest()
   if recorded is not None and (str(p),x.get('role','asset'),h) not in recorded:raise ValueError('Historical attachment does not match validated input')
   y['sha256']=h;items.append(y)
  d[k]=items
 return hashlib.sha256(json.dumps(d,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def cached_report(reviews,req,path,revision):
 """Reuse only full matching immutable request and validated input hashes.
 Source video or derivative source-generation digest binds the review to the
 exact revision. Keep original report path for frame-page verification.
 """
 try:
  want=fingerprint(req,path);rev=Path(revision);g=rev/'generation-manifest.json';gen_sha=hashlib.sha256(g.read_bytes()).hexdigest() if g.is_file() else None
  candidate=rev/'candidate.png'
 except (OSError,ValueError,KeyError,TypeError):return None
 for rp in sorted(Path(reviews).glob('*/terra/visual-validation-report.json'),reverse=True):
  try:
   r=json.loads(rp.read_text());prior=rp.parent.parent/'request.json';pr=json.loads(prior.read_text());files=r['inputs']['files']
   if r.get('provider',{}).get('model')!='gpt-6.1-terra':continue
   if not r.get('checks'):continue
   repair=pr.get('specification',{}).get('verified_repair',{})
   bound=(gen_sha and repair.get('source_generation_sha256')==gen_sha) or any(Path(x['path']).resolve().is_relative_to(rev.resolve()) for x in files if x.get('role') in ('video','candidate','candidate_image','sprite_contact_sheet','asset')) or any(x.get('path')==str(candidate.resolve()) for x in files)
   if not bound:continue
   recorded={(str(Path(x['path']).resolve()),x.get('role','asset'),x['sha256']) for x in files}
   if fingerprint(pr,prior,recorded)==want:return r,str(rp)
  except (OSError,ValueError,KeyError,TypeError):continue
 return None

def bootstrap(run,m,reviews,animations,active=False):
 """Seed prior known submissions from review evidence and exact revision links.
 Count the currently active pre-budget attempt conservatively if present.
 """
 with lock(run):
  if (Path(run)/'tera-budget.json').exists():return read(run)
  s={'version':VERSION,'epoch':uuid.uuid4().hex,'requests':[]};by_digest={};by_video={}
  for g in Path(animations).glob('*/*/r*/generation-manifest.json'):
   try:
    data=json.loads(g.read_text());by_digest[hashlib.sha256(g.read_bytes()).hexdigest()]=key(g.parent);by_video[key(data['video_path'])]=key(g.parent)
   except (OSError,ValueError,KeyError,TypeError):continue
  for p in Path(reviews).glob('*/request.json'):
   # A prepared provider prompt or completed report is evidence of an attempt.
   prompt=p.parent/'terra/prompt.txt';report=p.parent/'terra/visual-validation-report.json'
   if not prompt.is_file() and not report.is_file():continue
   try:
    req=json.loads(p.read_text());rep=req.get('specification',{}).get('verified_repair',{});rev=by_digest.get(rep.get('source_generation_sha256'))
    if not rev:
     for a in req.get('assets',[]):
      if a.get('role')=='video':rev=by_video.get(key(a.get('path')))
      if rev:break
      ap=Path(a.get('path') or '/nonexistent')
      if ap.name=='candidate.png' and ap.is_file():rev=key(ap.parent)
    s['requests'].append({'id':str(p.parent.name),'at':p.stat().st_mtime,'revision':rev,'source':'historical_request'})
   except (OSError,ValueError,TypeError):continue
  if active:s['requests'].append({'id':'in-flight-before-budget','at':time.time(),'revision':None,'source':'conservative_inflight_reservation'})
  write(run,s);return s
