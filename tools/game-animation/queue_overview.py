"""Read-only queue view. The current manifest, not historical status, defines scope."""
import collections,datetime,fcntl,hashlib,json
from html import escape
from pathlib import Path
from urllib.request import urlopen
PRIORITY_ORDER=('coworker_seated_typing','coworker_seated_listen','coworker_seated_talk_keyboard','coworker_seated_talking','coworker_seated_turn','coworker_seated_turn_back','coworker_stand_up','coworker_sit_down','coworker_exploration_talk','father_seated_typing','father_seated_turn','father_seated_turn_back','father_stand_up','father_sit_down','father_seated_talking','father_seated_idle_keyboard','father_seated_idle_turned','father_seated_talk_keyboard','father_lean_back','father_look_mug','father_notebook_write')
ACTIVE={'RENDERING','TERRA_REVIEW','POSE_RENDERING','TERRA_POSE_REVIEW','CORRECTIVE_RETRY'}
CANDIDATES={'FAMILY_CANDIDATE','CANDIDATE_REVIEW_REQUIRED','REVIEW_REQUIRED','LOOP_REVIEW_REQUIRED','OWNER_APPROVED_NEEDS_LOOP','POSE_REVIEW_REQUIRED'}
FAILED={'SEMANTIC_FAIL','TECHNICAL_FAIL','BLOCKED','OWNER_REJECTED_HOLD'}
def read(p):return json.loads(p.read_text())
def review_id(r):return hashlib.sha256(json.dumps([r['artifact'],r['manifest_sha256'],r['decision'],r.get('note','')],ensure_ascii=False).encode()).hexdigest()
def owner_order(reviews):
 order=sorted(reviews.items(),key=lambda x:x[1].get('recorded_at',''),reverse=True)
 order.sort(key=lambda x:x[1]['decision']!='VISUAL_APPROVED')
 return order
def snapshot(d):
 d=Path(d);run=d/'unattended-v001';m=read(d/'production-manifest.json');s=read(run/'status.json');state=s['jobs']
 p=d/'human-visual-reviews.json';human=read(p).get('reviews',{}) if p.exists() else {}
 processed=s.get('owner_reviews_processed',{});rows=[];order={k:i for i,(k,r) in enumerate(owner_order(human))}
 for i,j in enumerate(m['jobs']):
  jid=j['id'];v=state.get(jid,{});raw=v.get('status','QUEUED');r=human.get(jid,{});result=processed.get(review_id(r),{}) if r else {};owner=''
  if r:owner=('Approved' if r['decision']=='VISUAL_APPROVED' else 'Rejected')+' — '+(result.get('result','awaiting controller').replace('_',' ').lower())
  if j.get('kind')=='native_mirror':group='Native reuse';status='MIRRORED_REUSE';detail='Flip right walking start / loop / stop; no separate render.'
  elif raw in ACTIVE:group='Active';status=raw;detail=v.get('revision','')
  elif r and not result:group='Owner actions';status='APPROVAL_PENDING' if r['decision']=='VISUAL_APPROVED' else 'CORRECTION_PENDING';detail=r.get('note','')
  elif result.get('result') in ('REVIEW_ACTION_BLOCKED','RETRY_LIMIT','STALE_REVIEW'):group='Blocked / failed';status=result['result'];detail=result.get('reason',v.get('reason',''))
  elif raw in ('NATIVE_REUSE_PLANNED','PROVISIONAL_ENDPOINT','OWNER_APPROVED_FAMILY'):group='Native reuse' if raw=='NATIVE_REUSE_PLANNED' else 'Registered / approved';status=raw;detail=v.get('reason','')
  elif raw in CANDIDATES:group='Review / validation';status=raw;detail=v.get('reason','')
  elif raw in FAILED:group='Blocked / failed';status=raw;detail=v.get('reason','')
  else:group='Queued';status=raw;detail=''
  if group=='Owner actions':rank=(0,order[jid])
  elif jid in PRIORITY_ORDER:rank=(1,PRIORITY_ORDER.index(jid))
  elif j.get('kind') in ('ambient','existing_family'):rank=(2,i)
  elif jid.endswith('_pose'):rank=(3,i)
  elif 'spec' in j:rank=(4,i)
  else:rank=(5+{'required':0,'transition':1,'enhancement':2}.get(j.get('priority','required'),3),i)
  if isinstance(detail,str) and detail.startswith('/'):detail=Path(detail).name
  rows.append({'id':jid,'group':group,'status':status,'owner':owner,'detail':str(detail),'rank':rank,'raw':raw})
 rows.sort(key=lambda r:r['rank'])
 with (run/'controller.lock').open('a') as f:
  try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);running=False
  except BlockingIOError:running=True
 stop=(run/'STOP').exists();resume=(run/'resume-request').exists();c=state.get('_controller',{})
 mode='PAUSING — automatic reload pending' if running and stop and resume else 'PAUSING' if running and stop else 'RUNNING' if running else 'PAUSED' if stop else c.get('status','NOT_STARTED')
 return {'rows':rows,'counts':dict(collections.Counter(r['group'] for r in rows)),'mode':mode,'running':running,'resume':resume,'manifest':m['revision'],'loaded_manifest':c.get('manifest_revision'),'deferred':m.get('deferred_diagonal_movement',{}).get('job_count',0),'h3':s.get('h3_attempts',0),'budget':s.get('policy',{}).get('max_new_h3',64)}
def html(d,live=False):
 q=snapshot(d);rows=q['rows'];groups=('Active','Owner actions','Queued','Review / validation','Registered / approved','Native reuse','Blocked / failed')
 out=['<article style="margin:18px 0"><h2>Production queue</h2><p><strong>'+escape(q['mode'])+'</strong> · '+str(len(rows))+' active-scope entries · '+str(q['deferred'])+' diagonal jobs deferred · H3 attempts '+str(q['h3'])+' / '+str(q['budget'])+'</p><p>Manifest: '+escape(q['manifest'])+'</p>']
 if q['manifest']!=q['loaded_manifest']:out.append('<p><strong>Pending manifest adoption:</strong> controller is still using '+escape(str(q['loaded_manifest']))+'. The queue below reflects the saved scope; the next safe reload adopts it.</p>')
 if live:
  try:
   with urlopen('http://127.0.0.1:8198/status',timeout=1) as f:gpu=json.load(f)
   c=gpu.get('current') or {};p=c.get('progress') or {};mem=gpu.get('memory') or {}
   if c.get('status')=='running' and p.get('pct') is not None:
    pct=max(0,min(100,float(p['pct'])))
    out.append('<p>Shared H3 GPU: <strong>'+format(pct,'.1f')+'%</strong> · '+escape(str(p.get('phase_label','')))+' · '+str(round(float(p.get('elapsed_sec',0))/60,1))+' min elapsed</p><progress style="width:100%" max="100" value="'+str(pct)+'"></progress>')
   if mem.get('used_gb') is not None:out.append('<p>Unified memory: '+format(float(mem['used_gb']),'.1f')+' / '+str(mem.get('total_gb','?'))+' GB</p>')
  except Exception:out.append('<p>Live GPU telemetry unavailable; controller state shown.</p>')
 out.append('<p>'+ ' · '.join(escape(g)+': '+str(q['counts'].get(g,0)) for g in groups)+'</p><p><small>Refresh for current queue and GPU status. Order is planned controller priority, not a time guarantee. Historical deferred jobs are excluded; review statuses do not imply publication approval.</small></p>')
 for group in groups:
  items=[r for r in rows if r['group']==group]
  if not items:continue
  out.append('<details '+('open' if group in ('Active','Owner actions','Queued') else '')+'><summary><strong>'+escape(group)+' ('+str(len(items))+')</strong></summary><ol style="padding-left:22px">')
  for r in items:
   detail=escape(r['detail'])[:800];owner=escape(r['owner'])
   out.append('<li data-job="'+escape(r['id'])+'"><strong>'+escape(r['id'].replace('_',' '))+'</strong> — '+escape(r['status'].replace('_',' ').lower())+(' · '+owner if owner else '')+('<br><small>'+detail+'</small>' if detail else '')+'</li>')
  out.append('</ol></details>')
 out.append('<p><small>Snapshot '+datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')+'</small></p></article>')
 return '\n'.join(out)
