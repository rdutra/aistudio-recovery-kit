"""Read-only historical candidate selection. No approvals or source mutation."""
import json,hashlib,re
from pathlib import Path
from collections import Counter
import semantic_quality_policy as sq
VERSION='recovery-first-v1'
def load(p):
 try:return json.loads(Path(p).read_text())
 except (OSError,ValueError,TypeError):return {}
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def signature(rev):
 g=load(rev/'generation-manifest.json');s=load(rev/'source/animation-spec.json');m=load(Path(g.get('sprite_revision','/nonexistent'))/'manifest.json');q=load(g.get('qa_report'))
 if not g or not s or not m or not q.get('checks'):return None
 a=g.get('starting_image') or {};z=g.get('ending_image') or a
 # Match the original immutable references, not current filename alone.
 try:
  if any(sha(x['preserved_copy'])!=x['source_sha256'] or sha(x['source_path'])!=x['source_sha256'] for x in (a,z)):return None
  refs=[]
  for x in g.get('references',[]):
   if sha(x['stored_path'])!=x['sha256'] or sha(x['source_path'])!=x['sha256']:return None
   refs.append((x['role'],x['sha256']))
 except (OSError,KeyError,TypeError):return None
 if any(c.get('status')=='FAIL' for c in q['checks']):return None
 return (s['character'],s['id'],s['action'],s['orientation'],s['loop_behavior'],s.get('prop_ownership'),s.get('intended_endpoint'),s.get('motion_notes','').split('\n[Tera automatic correction]')[0].split('\nTerra identified concrete visual defects.')[0].split('\nOwner playback correction (mandatory):')[0].split('\nOwner final-playback feedback (mandatory):')[0].strip(),a['source_sha256'],z['source_sha256'],sorted(refs),m['palette']['version'],m['palette']['colors'],m['animation']['cell_size'],m['transform']['cell_anchor_px'])
def report_index(reviews):
 result={}
 for p in Path(reviews).glob('*/terra/visual-validation-report.json'):
  r=load(p);req=load(p.parent.parent/'request.json');spec=req.get('specification',{})
  if spec.get('verified_repair'):continue # Raw report only; derivative review must be exact.
  for a in r.get('inputs',{}).get('files',[]):
   if a.get('role')=='video' and a.get('path') and a.get('sha256'):
    key=a['sha256'];prev=result.get(key)
    if prev is None or p.stat().st_mtime>prev[0].stat().st_mtime:result[key]=(p,r)
 return result

def select(job,v,record,review,idx,history=()):
 rev=Path(v.get('revision') or '/nonexistent');sig=signature(rev)
 if sig is None:return []
 # An explicit owner rejection is never silently superseded by older work.
 if review and review.get('decision') in ('VISUAL_REJECTED','VISUAL_APPROVED'):return []
 rejected=set()
 for r in history:
  if not isinstance(r,dict):continue
  if r.get('decision')=='VISUAL_REJECTED' and r.get('artifact'):
   p=Path(r['artifact']);rejected.add(str(p.parent if p.name.startswith('playback_') else p))
 tried=set(record.get('historical_attempts',[]));out=[]
 for x in sorted(rev.parent.glob('r[0-9]*')):
  if not x.is_dir() or str(x) in rejected or signature(x)!=sig:continue
  g=load(x/'generation-manifest.json')
  if not Path(g.get('video_path') or '/nonexistent').is_file():continue
  hit=idx.get(g.get('video_sha256'))
  if not hit:continue
  rp,r=hit;spec=load(x/'source/animation-spec.json');a=sq.classify(r)
  if a['blockers']:continue
  if a['unresolved'] and not sq.playback_assessment(r,spec=spec,action_specific=True):continue
  key=hashlib.sha256(json.dumps([VERSION,sha(x/'generation-manifest.json'),sha(rp)],sort_keys=True).encode()).hexdigest()
  if key in tried:continue
  out.append({'revision':str(x),'report':str(rp),'key':key,'score':[len(a['unresolved']),len(a['repairable']),len(a['cosmetic_warnings']),-int(x.name[1:])],'current':x==rev})
 return sorted(out,key=lambda x:x['score'])

def repeated_defect(rev,idx):
 rev=Path(rev);counts=Counter()
 for p in sorted(rev.parent.glob('r[0-9]*'))[-6:]:
  g=load(p/'generation-manifest.json');hit=idx.get(g.get('video_sha256'))
  if not hit:continue
  text=' '.join(str(i) for x in hit[1].get('checks',[]) if x.get('status')=='FAIL' and x.get('name')=='intended_action_and_motion' for i in x.get('detected_issues',[])).lower()
  if re.search(r'\b(squat\w*|crouch\w*|knee\w* bend|leg flex\w*|step\w*|foot lifts?|feet lift|boots change position)\b',text):counts['lower_body_idle_drift']+=1
  if re.search(r'\b(rotat\w*|turn\w*|revers\w* orientation)\b',text):counts['orientation_drift']+=1
 return counts


def recovery_plan(job,v,state,manifest,review,processed,idx,history):
 if job.get('deferred') or job.get('pose_art_hold') or job.get('manual_pose_pair') or job.get('kind') in ('ambient','native_mirror','existing_family','character_design') or job['id'].endswith('_pose'):return None
 if v.get('status') not in ('SEMANTIC_FAIL','REVIEW_REQUIRED','LOOP_REVIEW_REQUIRED','CANDIDATE_REVIEW_REQUIRED') or v.get('automatic_retry_cancelled') or v.get('owner_visual_approval') or (review and not processed):return None
 if not manifest.get('retry_policy',{}).get('recovery_first'):return None
 rec=state.get('terra_auto_retries',{}).get(job['id'],{});choices=select(job,v,rec,review,idx,history)
 if not choices:return None
 c=choices[0];rid=hashlib.sha256(json.dumps(review or {},sort_keys=True).encode()).hexdigest()
 return {'count':int(rec.get('count',0))+1,'review_id':rid,'engine':'cpu','pose':False,'review_only':False,'evidence':None,'historical_recovery':c,'limit':5,'delay':900,'ltx_failures':int(rec.get('ltx_failures',0)),'key':[VERSION,job['id'],rid,c['key']]}

def strategy_for(spec,recurrence,record):
 if spec.get('action')!='idle':return None
 n=recurrence.get('lower_body_idle_drift',0)+recurrence.get('orientation_drift',0)
 if n<3:return None
 # The first alternate is an endpoint-constrained generator, not another prompt-only retry.
 # After an unsuccessful alternate, return to ordinary LTX with a concise positive prompt.
 previous=record.get('last_strategy')
 return 'positive_idle_ltx' if previous=='anchored_idle_h3' else 'anchored_idle_h3'
