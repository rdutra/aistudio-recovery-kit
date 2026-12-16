"""Settings for explicitly registered production controllers; no browser-supplied paths."""
import json,hashlib,fcntl,os,tempfile,datetime
from pathlib import Path
from external_queues import entries

def target(root,state,project_id):
 matches=[e for e in entries(Path(state)) if e.get('project_id')==project_id and e.get('unified') is True and isinstance(e.get('settings_manifest'),str)]
 if len(matches)!=1:raise LookupError('No configurable production pipeline for this project')
 entry=matches[0];rel=Path(entry['settings_manifest']);p=(Path(root)/rel).resolve(strict=True);scope=(Path(root)/'outputs').resolve()
 if rel.is_absolute() or not p.is_relative_to(scope) or p.name!='production-manifest.json' or not p.is_file():raise ValueError('Invalid registered pipeline settings target')
 return p

def snapshot(p,m):
 policy=m.get('retry_policy',{});g=policy.get('chatgpt_pose_fallback',{});t=policy.get('tera_validation_gate',True)
 values={'chatgpt_image_enabled':g.get('enabled') is True,'terra_validation_enabled':t is not False,'rigged_animation_enabled':policy.get('rigged_animation_enabled') is True}
 return {**values,'version':hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest(),'saved_at':policy.get('settings_saved_at'),'applies':'next_job','owner_approval_required':True,'deterministic_qc_required':True,'pose_registration_requires_tera':False}

def read(root,state,project_id):
 p=target(root,state,project_id);return snapshot(p,json.loads(p.read_text()))

def save(root,state,project_id,values):
 p=target(root,state,project_id)
 with (p.parent/'pipeline-settings.lock').open('a') as f:
  fcntl.flock(f,fcntl.LOCK_EX);m=json.loads(p.read_text());before=snapshot(p,m)
  if values['version']!=before['version']:raise RuntimeError('Settings changed; reload before saving')
  if values.get('rigged_animation_enabled') is None:values={**values,'rigged_animation_enabled':before['rigged_animation_enabled']}
  if all(values[k]==before[k] for k in ('chatgpt_image_enabled','terra_validation_enabled','rigged_animation_enabled')):return before
  policy=m.setdefault('retry_policy',{});policy.setdefault('chatgpt_pose_fallback',{})['enabled']=values['chatgpt_image_enabled'];policy['tera_validation_gate']=values['terra_validation_enabled'];policy['rigged_animation_enabled']=values['rigged_animation_enabled'];policy['settings_saved_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
  with tempfile.NamedTemporaryFile('w',dir=p.parent,prefix='.pipeline-settings-',delete=False) as t:
   json.dump(m,t,indent=2);t.write('\n');t.flush();os.fsync(t.fileno());tmp=t.name
  os.chmod(tmp,p.stat().st_mode & 0o777);os.replace(tmp,p)
  return snapshot(p,m)
