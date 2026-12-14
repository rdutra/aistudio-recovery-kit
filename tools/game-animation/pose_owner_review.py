"""Direct owner pose decisions; exact source and registered pixels, no Tera."""
import json,hashlib,os,tempfile,math,datetime,shutil
from pathlib import Path
VERSION='owner-pose-review-v1'
KEYS=('reference_head_height','candidate_head_height','candidate_foot_x','candidate_foot_y','candidate_hip_x','candidate_hip_y')

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def write(p,d):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.NamedTemporaryFile('w',dir=p.parent,delete=False) as f:json.dump(d,f,indent=2);f.write('\n');tmp=f.name
 os.replace(tmp,p)
def scope(d,p):
 p=Path(p).resolve(strict=True)
 if not p.is_relative_to(Path(d).resolve()) or not p.is_file():raise ValueError('Pose evidence outside production scope')
 return p

def verify_pixels(p,palette):
 from PIL import Image
 import numpy as np
 with Image.open(p) as im:a=np.array(im.convert('RGBA'));bbox=im.convert('RGBA').getbbox()
 if a.shape!=(576,384,4) or not bbox or bbox[3]!=521 or not np.isin(a[:,:,3],[0,255]).all() or np.any(a[a[:,:,3]==0,:3]) or not set(map(tuple,a[a[:,:,3]>0,:3]))<=set(map(tuple,palette)):raise ValueError('Registered pose failed palette, alpha, size or ground checks')

def validate_landmarks(data):
 if not isinstance(data,dict) or set(data)!=set(KEYS) or any(type(v) not in (float,int) or not math.isfinite(v) or v<0 or v>4096 for v in data.values()):raise ValueError('Provide all six valid original-pixel landmark measurements')
 return {'usable':True,'reason':'Owner-provided measurements; no AI estimate',**data}

def stage(c,j,folder,landmarks=None):
 folder=Path(folder).resolve();raw=scope(c.d,folder/'candidate.png');ref=scope(c.d,folder/'reference.png');req=scope(c.d,folder/'request.json');request=read(req)
 if sha(ref)!=request['reference_sha256']:raise ValueError('Reference hash mismatch')
 standing=request['pose'].startswith('standing_');registered=None;hip=None
 # Check actual matte and clipping even when seated registration needs measurements.
 from PIL import Image
 import numpy as np
 from sprite_processor import matte
 with Image.open(raw) as im:source=im.convert('RGB')
 _,a=matte(np.array(source),{'chroma_rgb':[0,255,0],'matte':{'method':'screen_v2','min_green':135,'green_excess':45,'exact_color_distance':8,'min_component_area':4,'thin_feature_span':8,'spill_excess':30,'spill_limit':12}})
 bbox=Image.fromarray(a).getbbox()
 if not bbox or bbox[0]<3 or bbox[1]<3 or bbox[2]>source.width-3 or bbox[3]>source.height-3:raise ValueError('Pose matte or clipping failed')
 if standing or landmarks is not None:
  registered,hip=c.register_pose(j,folder,j.split('_')[0],manual_review=True,manual_landmarks=validate_landmarks(landmarks) if landmarks is not None else None)
  verify_pixels(registered,c.character_palette(j.split('_')[0]))
 files={'candidate':raw,'reference':ref,'request':req}
 with Image.open(ref) as image:reference_size=list(image.size)
 if not standing:
  view='left' if 'left' in request['view'] else 'right';canonical=c.reference_path(j.split('_')[0],view)
  if not canonical.is_file():canonical=c.reference_path(j.split('_')[0],'front')
  copied=folder/'owner-registration-reference.png'
  if not copied.exists():shutil.copy2(canonical,copied)
  if sha(canonical)!=sha(copied):raise ValueError('Canonical registration reference changed')
  files['registration_reference']=copied
  with Image.open(copied) as image:reference_size=list(image.size)
 if registered:files.update(registered=registered,registration=registered.parent/'registration.json')
 manifest={'version':VERSION,'job':j,'stage':'registered' if registered else 'landmarks','files':{k:{'path':str(p),'sha256':sha(p)} for k,p in files.items()},'hip':hip,'source_size':list(source.size),'reference_size':reference_size,'semantic_gate':'SKIPPED','production_approval':False}
 digest=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest();path=folder/('owner-pose-'+digest+'.json');write(path,manifest)
 c.update(j,status='POSE_OWNER_REVIEW',folder=str(folder),pose_review_manifest=str(path),registered_candidate=str(registered) if registered else None,registered_metadata=str(registered.parent/'registration.json') if registered else None,report=None,registered_report=None,validation_pending=None,budget_wait=None,semantic_gate='SKIPPED',reason='Owner review of registered pose; Tera skipped' if registered else 'Owner review: supply seated landmarks to prepare registered preview; Tera skipped')

def artifact(d,j,v):
 if v.get('status')!='POSE_OWNER_REVIEW':raise ValueError('Pose not awaiting owner review')
 p=scope(d,v['pose_review_manifest']);m=read(p)
 if m.get('version')!=VERSION or m.get('job')!=j or m.get('stage') not in ('registered','landmarks'):raise ValueError('Invalid pose review manifest')
 for f in m['files'].values():
  if sha(scope(d,f['path']))!=f['sha256']:raise ValueError('Pose evidence changed; refresh')
 if Path(m['files']['candidate']['path']).parent.resolve()!=Path(v['folder']).resolve():raise ValueError('Pose revision changed')
 return p,m,sha(p)

def decision_path(d,digest):return Path(d)/'owner-pose-decisions'/(digest+'.json')
def pending(d,j,v):
 if v.get('status')!='POSE_OWNER_REVIEW':return None
 try:
  p,m,h=artifact(d,j,v);f=decision_path(d,h)
  if not f.is_file():return None
  r=read(f)
  return r if r.get('job')==j and r.get('manifest_sha256')==h and r.get('decision') in ('approve','reject','prepare') else None
 except (OSError,ValueError,KeyError):return None

def submit(d,j,v,decision,note,landmarks=None):
 p,m,h=artifact(d,j,v)
 if decision=='approve' and m['stage']!='registered':raise ValueError('Prepare registered preview before approval')
 if decision=='prepare' and m['stage']!='landmarks':raise ValueError('Pose already registered')
 if decision=='prepare':validate_landmarks(landmarks)
 if decision not in ('prepare','approve','reject') or decision=='reject' and not note.strip():raise ValueError('Invalid pose decision')
 f=decision_path(d,h)
 if f.exists():raise ValueError('Pose decision already recorded')
 r={'job':j,'manifest_sha256':h,'manifest':str(p),'decision':decision,'note':note[:1800],'landmarks':landmarks if decision=='prepare' else None,'recorded_at':datetime.datetime.now(datetime.timezone.utc).isoformat()};write(f,r);return r

def apply(c,j):
 v=c.state['jobs'][j];r=pending(c.d,j,v)
 if not r:raise ValueError('No current owner pose decision')
 p,m,h=artifact(c.d,j,v)
 if r['decision']=='prepare':
  try:stage(c,j,Path(v['folder']),r['landmarks'])
  except (ValueError,OSError,KeyError) as exc:
   # Retain failed measurements in history and allow another manual preparation.
   old=decision_path(c.d,h);failed=old.with_name(old.stem+'-failed-'+datetime.datetime.now().strftime('%Y%m%d%H%M%S%f')+'.json');os.replace(old,failed);c.update(j,status='POSE_OWNER_REVIEW',reason='Registration refused: '+str(exc));return
 elif r['decision']=='reject':
  c.update(j,status='POSE_REVIEW_REQUIRED',reason='Owner pose correction: '+r['note'],pose_review_manifest=None,registered_candidate=None,registered_metadata=None,validation_pending=None);return
 else:
  path=scope(c.d,m['files']['registered']['path']);verify_pixels(path,c.character_palette(j.split('_')[0]));hip=m.get('hip')
  if not read(Path(v['folder'])/'request.json')['pose'].startswith('standing_') and (not isinstance(hip,list) or len(hip)!=2 or not 320<=hip[1]<=420):raise ValueError('Invalid seated hip anchor')
  c.update(j,status='PROVISIONAL_ENDPOINT',path=str(path),hip=hip,pose_owner_approval=r,semantic_gate='SKIPPED',validation_pending=None,reason='Owner-approved registered pose; conditioning only, no publication');return
