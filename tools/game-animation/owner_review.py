"""Revision-bound owner feedback. Only the controller consumes jobs; never execute review text."""
from pathlib import Path
import datetime,fcntl,hashlib,json,os,tempfile,copy
from build_animation_review import ROOT,DEFAULT
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def artifact_manifest(folder):
 p=Path(folder)/'family_manifest.json'
 return p if p.is_file() else Path(folder)/'generation-manifest.json'
def ledger(d):
 p=d/'human-visual-reviews.json'
 return read(p) if p.exists() else {'version':2,'reviews':{},'history':[]}
def current_artifact(d,jid):
 state=read(d/'unattended-v001/status.json')['jobs'].get(jid,{})
 if state.get('family'):
  p=Path(state['family'])
  if artifact_manifest(p).is_file():return p
 rev=Path(state.get('revision',''))
 if (rev/'generation-manifest.json').is_file():return rev
 spec=Path(state.get('spec',''))
 if spec.is_file():
  s=read(spec);root=ROOT/'outputs/animations-anthropos-production-20261206'/s['character']/s['id']
  matches=sorted(root.glob('r*/generation-manifest.json'))
  if matches:return matches[-1].parent
 raise ValueError('No reviewable artifact')
def decision_id(r):
 return hashlib.sha256(json.dumps([r['artifact'],r['manifest_sha256'],r['decision'],r.get('note','')],ensure_ascii=False).encode()).hexdigest()
def submit(d,jid,decision,note,expected_hash=None,explicit_artifact=None,followup=None):
 if decision not in ('VISUAL_APPROVED','VISUAL_REJECTED'):raise ValueError('Invalid decision')
 note=note.strip()[:1800]
 if decision=='VISUAL_REJECTED' and not note:raise ValueError('Rejection requires a specific note')
 if jid not in {j['id'] for j in read(d/'production-manifest.json')['jobs']}:raise ValueError('Unknown job')
 p=d/'human-visual-reviews.json'
 with (d/'owner-review.lock').open('a') as f:
  fcntl.flock(f,fcntl.LOCK_EX)
  folder=Path(explicit_artifact) if explicit_artifact else current_artifact(d,jid)
  m=artifact_manifest(folder);digest=sha(m)
  if expected_hash and digest!=expected_hash:raise ValueError('Candidate changed. Refresh and review the new revision.')
  data=ledger(d);r={'decision':decision,'artifact':str(folder),'manifest_sha256':digest,'authority':'Owner playback review','note':note,'scope':'Visual only; technical gates and production publication not overridden','recorded_at':now()}
  if followup:r['followup_artifact']=str(followup)
  previous=data['reviews'].get(jid)
  if previous and decision_id(previous)==decision_id(r):return previous
  if previous:data.setdefault('history',[]).append({'job':jid,**previous})
  data['version']=2;data['reviews'][jid]=r
  with tempfile.NamedTemporaryFile('w',dir=d,prefix='.owner-review-',delete=False) as t:
   json.dump(data,t,indent=2);t.write('\n');tmp=t.name
  os.replace(tmp,p)
  return r
def valid(r):
 try:return sha(artifact_manifest(r['artifact']))==r['manifest_sha256']
 except (OSError,KeyError):return False
def corrected_spec(s,review,terra_notes=()):
 result=copy.deepcopy(s)
 result['motion_notes']+='\nOwner playback correction (mandatory): '+review['note'][:1800]
 if terra_notes:result['motion_notes']+='\nAdditional QA corrections: '+' '.join(terra_notes)[:1200]
 result['generation']['seed']=int(result['generation'].get('seed',62100))+2000
 return result
