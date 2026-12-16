"""Portable animation production lifecycle. Local projects implement their review and asset hooks."""
from pathlib import Path
import copy,datetime,hashlib,json,os,subprocess,sys
from PIL import Image
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'tools/vision-validator'),str(ROOT/'tools/sprite-processor'),str(ROOT/'web/backend')]
import vision_validator as vv
from project_context import load_profile
from review_animation_revision import build_request
import generate_game_animation as ga
import recover_animation as recovery
import recover_server_render as server_recovery
import finalize_registered_motion as motion_finalizer
import temporal_evidence,terra_retry,semantic_quality_policy as sq
import validation_circuit as circuit
import recovery_first
import tera_budget as budget
import motion_preflight as local_qc
import chatgpt_pose
import validation_gate as gate
import production_queue_controls as studio_control
from animation_backend import require_video_allowed
from generation_policy import resolve_policy,exhausted,check_resources,ResourceHold,ResourceWait
from production_project import ProjectConfig,migrate_reference,StrategyRegistry

def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()

def read(p):return json.loads(Path(p).read_text())

def write(p,d):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix(p.suffix+'.tmp');tmp.write_text(json.dumps(d,indent=2)+'\n');os.replace(tmp,p)

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def failures(report):return [x for x in report.get('checks',[]) if x['status']=='FAIL']

def corrections(report):
 return list(dict.fromkeys(x['corrective_generation_instructions'].strip() for x in failures(report) if x.get('corrective_generation_instructions','').strip()))

def gate_motion(report):
 checks={x['name']:x for x in report.get('checks',[])}
 return not failures(report) and all(checks.get(n,{}).get('status')=='PASS' for n in ('character_identity','view_direction','intended_action_and_motion','missing_or_deformed_limbs','character_and_prop_continuity','illustrated_style_fidelity'))

def retry_spec(spec,report,revision):
 result=copy.deepcopy(spec);result['revision']=revision
 # Feedback is data, never executable. Do not change canonical inputs, palette, camera or quality.
 advice=' '.join(corrections(report))[:1800]
 result['motion_notes']+='\nTerra identified concrete visual defects. Correction: '+advice
 result['generation']['seed']=int(result['generation'].get('seed',62100))+1000
 return result

def select_engine(spec,job):
 """Apply the queue's explicit engine to a new attempt, never to an existing export."""
 s=copy.deepcopy(spec)
 engine=job.get('generation_engine',s['generation'].get('engine','h3'))
 if engine not in ('ltx','h3'):raise ValueError('Unsupported queue generation_engine: '+str(engine))
 g=s['generation'];g['engine']=engine
 if engine=='ltx':
  if s.get('end_image') and Path(s['starting_image']).resolve()!=Path(s['end_image']).resolve():
   raise ValueError('LTX single-image mode cannot guarantee distinct canonical endpoints; use H3')
  g['mode']='i2v';g['quality']=job.get('ltx_quality','balanced')
  g.pop('h3_quality',None);g.pop('h3_length',None);g.pop('h3_orientation',None)
  # Canonical sprite cells stay at native resolution. Pad only to a 32px multiple.
  with Image.open(s['starting_image']) as im:w,h=im.size
  s['preparation']={'upscale_factor':1,'padding_px':{'left':0,'top':0,'right':(-w)%32,'bottom':(-h)%32}}
 else:
  g['mode']='keyframe';g.setdefault('h3_quality','high');g.setdefault('h3_length','3s');g['job_timeout_seconds']=max(7200,g.get('job_timeout_seconds',3600))
  g.pop('quality',None)
 return s

def plausible_cycle(c,n):
 return 1<=c['start']<c['end_exclusive']<n-1 and c['score']<=.5 and .5<=c['seam_ratio']<=1.8


class ProductionController:
 def __init__(self,project,wait=()):
  self.project=project;self.b=project.path('base');self.d=project.path('production');self.profile=project.path('profile');self.profile_data,_=load_profile(self.profile)
  self.out=project.path('animations');self.reviews=project.path('reviews');self.run=self.d/'unattended-v001';self.run.mkdir(parents=True,exist_ok=True)
  self.statepath=self.run/'status.json';self.state=read(self.statepath) if self.statepath.exists() else {'started':now(),'jobs':{},'h3_attempts':0,'pose_attempts':0,'production_approval':False}
  self.wait=wait;self.palette=read(self.profile.parent/self.profile_data['palette']['path'])['colors'];self.P=sys.executable;self.manifest=project.manifest();self.state['policy']=resolve_policy(self.manifest)
 def update(self,j,**kw):
  self.state['jobs'].setdefault(j,{}).update(kw,updated=now());self.state['updated']=now();write(self.statepath,self.state);print(now(),j,kw,flush=True)
 def process_owner_reviews(self,*args,**kwargs):
  raise NotImplementedError('Owner review adapter must be supplied')
 def reference_path(self,char,view):
  root=Path(self.manifest.get('character_reference_dirs',{}).get(char,str(self.project.path('reference_dir'))));return root/f'{char}_{view}.png'
 def queue_spec(self,s,j):
  job=next(x for x in self.manifest['jobs'] if x['id']==j)
  rule=self.project.data.get('reference_migrations',{}).get(j)
  s=migrate_reference(s,job,rule,self.manifest,self.endpoint,self.reference_path) if rule else s
  return self.select_for_job(s,job)
 def select_for_job(self,s,job):
  j=job['id']
  if self.manifest.get("retry_policy",{}).get("autonomous_terra"):
   job={**job,"generation_engine":getattr(self,"_retry_engine",None) or terra_retry.engine(s)}
  selected=select_engine(s,job)
  if self.manifest.get('retry_policy',{}).get('autonomous_terra') and selected['generation']['engine']=='h3':
   # Draft first, then Standard only if a previous Draft attempt failed semantic QA.
   state=getattr(self,'state',{}).get('jobs',{}).get(j,{})
   prior=Path(state.get('spec') or '')
   previous=read(prior).get('generation',{}) if prior.is_file() else {}
   floor='standard' if previous.get('engine')=='h3' and previous.get('h3_quality')=='draft' and state.get('status') in ('SEMANTIC_FAIL','REVIEW_REQUIRED','CORRECTIVE_RETRY') else 'draft'
   selected['generation'].update(ga.shortest_h3_preset(selected,ga.live_capabilities(),ROOT,min_quality=floor))
  return selected

 def stop_requested(self):
  return getattr(self,'_studio_stop',self.run/'STOP').exists()

 def resource_preflight(self):
  try:check_resources(ROOT,self.state['policy'])
  except ResourceHold as exc:
   getattr(self,'_studio_stop',self.run/'STOP').write_text('Resource hold: '+str(exc)+'\n')
   self.update('_controller',status='RESOURCE_HOLD',reason=str(exc),production_approval=False)
   raise

 def command(self,cmd,log,timeout):
  log.parent.mkdir(parents=True,exist_ok=True)
  with log.open('w') as f:return subprocess.run([str(x) for x in cmd],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=timeout).returncode

 def validator_call(self,fn,*args,pending=None,**kwargs):
  if not gate.enabled(self.manifest):raise gate.Disabled("Tera is disabled; provider call refused")
  token=None
  if budget.enabled(self.manifest):
   v=self.state['jobs'].get(getattr(self,'_budget_job',None),{})
   revision=(pending or {}).get('revision') or budget.revision_path(v)
   token=vv.TERRA_RESERVATION.set(lambda:budget.reserve(self.run,self.manifest,revision,pending))
  try:
   if not circuit.enabled(self.manifest):return fn(*args,**kwargs)
   return circuit.call(self.run,fn,*args,pending=pending,**kwargs)
  finally:
   if token is not None:vv.TERRA_RESERVATION.reset(token)

 def motion_preflight(self,rev,family=None):
  """Save independently measured evidence before any paid semantic call."""
  j=getattr(self,'_budget_job',None);rev=Path(rev).resolve()
  g=read(rev/'generation-manifest.json');q=read(g['qa_report']);hard=[c for c in q['checks'] if c['status']=='FAIL']
  if hard:
   result={'version':local_qc.VERSION,'scope':'Existing independent technical QC; no semantic model used','outcome':'FAIL','checks':[{'name':c['name'],'status':'FAIL','detail':c.get('detail') or 'Existing technical integrity failure'} for c in hard],'revision':str(rev),'family':str(family) if family else None,'source':{'generation_manifest_sha256':sha(rev/'generation-manifest.json'),'technical_report_sha256':sha(g['qa_report'])}}
  else:
   try:result=local_qc.inspect(rev,family)
   except local_qc.IntegrityError as exc:
    result={'version':local_qc.VERSION,'scope':'Independent checksum verification','outcome':'FAIL','checks':[{'name':'local_source_integrity','status':'FAIL','detail':str(exc)}],'revision':str(rev),'family':str(family) if family else None,'source':{'generation_manifest_sha256':sha(rev/'generation-manifest.json')}}
   except (OSError,KeyError,ValueError,TypeError) as exc:
    result={'version':local_qc.VERSION,'scope':'Unsupported or unavailable geometry evidence; no local pass asserted','outcome':'UNAVAILABLE','checks':[],'reason':str(exc),'revision':str(rev),'family':str(family) if family else None,'source':{'generation_manifest_sha256':sha(rev/'generation-manifest.json')}}
  key=hashlib.sha256(json.dumps([local_qc.VERSION,str(rev),result.get('source'),str(family),result['outcome']],sort_keys=True).encode()).hexdigest()[:20]
  path=self.run/'motion-preflight'/(key+'.json')
  if not path.exists():write(path,result)
  if j:self.update(j,motion_preflight_report=str(path),motion_preflight_outcome=result['outcome'])
  if result['outcome']=='FAIL':raise local_qc.Rejected(rev,path,result)
  return result

 def local_rejection(self,j,exc):
  v=self.state['jobs'].get(j,{})
  failures=[c for c in exc.report['checks'] if c['status']=='FAIL'];issues=[c['name']+': '+str(c.get('detail','')) for c in failures]
  self.update(j,status='LOCAL_MOTION_FAIL',revision=exc.revision,report=None,family=None,semantic_policy=None,validation_pending=None,budget_wait=None,motion_preflight_report=exc.path,motion_preflight_outcome='FAIL',reason=str(exc)+'; no Terra request sent',issues=issues,local_motion_failure_count=int(v.get('local_motion_failure_count',0))+1)

 def semantic(self,rev,name,pose=False,enhanced=False,family=None):
  if not pose and (local_qc.enabled(self.manifest) or not gate.enabled(self.manifest)) and (Path(rev)/'generation-manifest.json').is_file():self.motion_preflight(rev,family)
  if not gate.enabled(self.manifest):
   if pose:raise gate.Disabled('Tera disabled; pose needs semantic registration before conditioning')
   r=gate.receipt(rev);p=self.run/'semantic-bypasses'/(r['source_generation_sha256']+'.json');write(p,r);return r,str(p)
  if not pose and getattr(self,'_offline_stage',False):
   raise circuit.ProviderWait('Offline staging complete; saved render awaits budgeted semantic validation',{'revision':str(rev),'pose':False,'enhanced':enhanced,'family':str(family) if family else None})
  # Keep immutable baseline QA hashes for other characters. New characters may pin an independent profile.
  character=read(rev/"source/animation-spec.json")["character"] if not pose and (rev/"source/animation-spec.json").is_file() else name.split("_",1)[0]
  profile=Path(self.manifest.get("character_profiles",{}).get(character,str(self.profile)))
  load_profile(profile)
  # Adopt already completed reports for exact matching immutable revision. Never use failed transport as artistic failure.
  for p in ([] if enhanced or budget.enabled(self.manifest) else sorted(self.reviews.glob(name+'*/terra/visual-validation-report.json'),reverse=True)):
   r=read(p)
   # Verify candidate identity using actual attachment hashes, not filename alone.
   req=read(p.parent.parent/'request.json')
   candidate=rev/'candidate.png' if pose else rev/'contact_sheet.png'
   if not pose and (rev/'generation-manifest.json').exists():candidate=Path(read(rev/'generation-manifest.json')['sprite_revision'])/'contact_sheet.png'
   if candidate and candidate.is_file() and any(x.get('path')==str(candidate.resolve()) and x.get('sha256')==sha(candidate) for x in r['inputs']['files']) and req['specification'].get('art_context',{}).get('profile_sha256')==sha(profile):
    return r,str(p)
  dest=self.reviews/(name+'_auto_'+datetime.datetime.now().strftime('%Y%m%d%H%M%S%f'));dest.mkdir(parents=True)
  req=build_request(profile,rev,dest,pose)
  if not pose and sq.policy_enabled(self.manifest):req["specification"]["severity_aware_qa"]=True
  if not pose and self.manifest.get('retry_policy',{}).get('action_specific_qa'):req['specification']['action_specific_qa']=True
  if enhanced:req=temporal_evidence.augment(req,rev,dest/'temporal',family)
  path=dest/'request.json';write(path,req)
  if budget.enabled(self.manifest):
   hit=budget.cached_report(self.reviews,req,path,rev)
   if hit:
    write(dest/'cache-hit.json',{'report':hit[1],'revision':str(rev),'credit_request':False});return hit
  try:r=self.validator_call(vv.run,path,dest/'terra',provider_name='codex_cli',model='gpt-6.1-terra',timeout=240,corrective=True,retry_limit=1,pending={'revision':str(rev),'pose':pose,'enhanced':enhanced,'family':str(family) if family else None,'request':str(path)})
  except Exception as exc:
   write(dest/'review-blocked.json',{'status':'REVIEW_REQUIRED','reason':str(exc)});raise
  return r,str(dest/'terra/visual-validation-report.json')

 def nextrev(self,s):
  p=self.out/s['character']/s['id'];return 'r%03d'%(max([0]+[int(x.name[1:]) for x in p.glob('r[0-9]*') if x.name[1:].isdigit()])+1)

 def is_deferred(self,j):
  return any(x['id']==j and x.get('deferred',False) for x in self.manifest['jobs']) or (hasattr(self,'d') and studio_control.held(self.d,j))

 def generate(self,s,j):
  if self.is_deferred(j):raise RuntimeError('Deferred asset; explicit reactivation required')
  if self.stop_requested():raise RuntimeError('Stop requested; no new generation')
  require_video_allowed(self.manifest)
  s=self.queue_spec(s,j);engine=s['generation']['engine'];counter=engine+'_attempts'
  if exhausted(self.state.get(counter,0),self.state['policy']['max_new_'+engine]):raise RuntimeError(engine.upper()+' optional budget exhausted')
  self.resource_preflight()
  ga.validate_spec(s)
  s['revision']=self.nextrev(s);p=self.run/'specs'/f'{j}_{s["revision"]}.json';write(p,s)
  self.state[counter]=self.state.get(counter,0)+1;self.update(j,status='RENDERING',spec=str(p),revision=s['revision'],generation_engine=engine,family=None,owner_visual_approval=False,recovered_from=None,report=None,semantic_policy=None,semantic_gate=None,validation_pending=None,budget_wait=None,motion_preflight_report=None,motion_preflight_outcome=None,issues=[] )
  dest=self.out/s['character']/s['id']/s['revision']
  rc=self.command([self.P,ROOT/'tools/game-animation/generate_game_animation.py',p,'--output-root',self.out],self.run/'logs'/f'{j}_{s["revision"]}.log',int(s['generation'].get('job_timeout_seconds',3600))+3900)
  if rc>1 or not (dest/'generation-manifest.json').is_file():
   if (dest/'source/sprite-config.json').is_file() and (dest/'source/phosphene-client-metadata.json').is_file():
    return self.recover_render(j,dest)
   if (dest/'source/generation-failure.json').is_file():
    try:server_recovery.stage(dest)
    except Exception as exc:raise RuntimeError('Server recovery unavailable: '+str(exc)+'; inspect log; no blind retry') from exc
    return self.recover_render(j,dest)
   raise RuntimeError('Generation infrastructure failure; inspect log; no blind retry')
  return dest

 def recover_render(self,j,original):
  """One automatic CPU recovery per immutable source; never spend another render."""
  original=Path(original).resolve()
  attempts=self.state.setdefault('automatic_recovery_attempts',{})
  key=str(original)
  prior=attempts.get(key)
  if prior:
   # A completed export may be adopted after a crash between export and status write.
   for manifest in sorted(original.parent.glob('r*/generation-manifest.json'),reverse=True):
    g=read(manifest)
    if g.get('recovered_from')==key:
     self.update(j,revision=str(manifest.parent),recovered_from=key,report=None)
     return manifest.parent
   raise RuntimeError(f'Automatic recovery already attempted for {original}; manual inspection required')
  recovery.plan(original)
  attempts[key]={'job':j,'status':'STARTED','started':now()}
  self.update(j,status='RECOVERING',revision=str(original),recovered_from=key,report=None)
  try:
   result=recovery.recover(original)
   target=Path(result['revision'])
   attempts[key].update(status='COMPLETE',target=str(target),qa_status=result['qa_status'],finished=now())
   self.update(j,revision=str(target),recovered_from=key,report=None)
   # Owner-directed retries are bound to the actual recovered immutable revision.
   for record in self.state.get('owner_retry_records',{}).values():
    if record.get('target') and Path(record['target']).resolve()==original:record['target']=str(target)
   write(self.statepath,self.state)
   return target
  except Exception as exc:
   attempts[key].update(status='FAILED',error=str(exc),finished=now())
   self.update(j,status='BLOCKED',reason=f'Automatic CPU recovery failed: {exc}; no GPU retry')
   raise RuntimeError(f'Automatic CPU recovery failed: {exc}; no GPU retry') from exc

 def finalize_motion(self,j,s,rev,r,rp,owner_approved=False,trim_holds=False):
  g=read(rev/'generation-manifest.json'); sprite=Path(g['sprite_revision']);q=read(g['qa_report']); m=read(sprite/'manifest.json')
  tech_fail=[x['name'] for x in q['checks'] if x['status']=='FAIL']
  if tech_fail:self.update(j,status='TECHNICAL_FAIL',revision=str(rev),issues=tech_fail,report=rp);return
  skipped=gate.valid(self.manifest,rev,r)
  severity=sq.classify(r) if sq.policy_enabled(self.manifest) and not skipped else None
  playback=sq.playback_assessment(r,spec=s,action_specific=self.manifest.get('retry_policy',{}).get('action_specific_qa') is True) if severity is not None and not owner_approved and self.manifest.get("retry_policy",{}).get("playback_uncertainty_owner_review") else None
  if not owner_approved and not skipped:
   if severity is not None:
    self.update(j,semantic_policy=severity)
    if severity['blockers']:self.update(j,status='SEMANTIC_FAIL',revision=str(rev),report=rp,reason='Structural or material semantic failure');return
    if severity['unresolved'] and playback is None:self.update(j,status='REVIEW_REQUIRED',revision=str(rev),report=rp,reason='Unresolved critical visual evidence');return
   else:
    if failures(r):self.update(j,status='SEMANTIC_FAIL',revision=str(rev),report=rp);return
    if not gate_motion(r):self.update(j,status='REVIEW_REQUIRED',revision=str(rev),report=rp,reason='Unresolved semantic evidence; do not automatically approve');return
  # A single deterministic derivative; a new playback review is revision-bound.
  try:
   candidate=motion_finalizer.finalize(rev,s,plausible_cycle,trim_holds=True) if trim_holds else motion_finalizer.finalize(rev,s,plausible_cycle)
  except (ValueError,OSError,KeyError) as exc:
   self.update(j,status='OWNER_APPROVED_NEEDS_LOOP' if owner_approved and s['loop_behavior']=='loop' else 'LOOP_REVIEW_REQUIRED' if s['loop_behavior']=='loop' else 'CANDIDATE_REVIEW_REQUIRED',revision=str(rev),report=rp,reason='Post-processing requires review: '+str(exc),finalizer_attempt=motion_finalizer.VERSION,finalizer_source=str(rev));return
  verified=motion_finalizer.verify(candidate)
  if playback is not None:
   try:binding=temporal_evidence.verify_review_binding(rev,candidate,r,rp)
   except (ValueError,OSError,KeyError,TypeError) as exc:
    self.update(j,status='REVIEW_REQUIRED',revision=str(rev),report=rp,reason='Playback-only uncertainty needs verified derivative evidence: '+str(exc));return
   severity=playback;severity['playback_evidence_binding']=binding;self.update(j,semantic_policy=severity)
  partial=verified.get('kind')=='gait_partial'
  if partial and self.manifest.get('retry_policy',{}).get('autonomous_terra') and not owner_approved:
   self.update(j,status='LOOP_REVIEW_REQUIRED',revision=str(rev),report=rp,family=str(candidate),reason='Incomplete gait: generate a complete start, cycle and stop with exact canonical return');return
  if skipped:self.update(j,semantic_policy=None,semantic_gate='SKIPPED',validation_pending=None,budget_wait=None)
  warning_note='; cosmetic warnings: '+'; '.join(str(issue) for x in severity['cosmetic_warnings'] for issue in x['issues'])[:1200] if severity and severity['cosmetic_warnings'] else ''
  if skipped:warning_note+='; Tera disabled: semantic quality unverified, owner review mandatory'
  if playback is not None:warning_note+='; owner playback review required: '+ '; '.join(str(i) for x in playback['playback_warnings'] for i in x['issues'])[:900]
  self.update(j,status='FAMILY_CANDIDATE',revision=str(rev),report=rp,family=str(candidate),reason='Start and gait cycle recovered; stop transition missing, not integration-ready' if partial else 'Deterministic playback candidate; exact canonical boundaries; new playback approval required'+warning_note,finalizer_attempt=motion_finalizer.VERSION,finalizer_source=str(rev),source_visual_approval=owner_approved,owner_visual_approval=False)

 def animation(self,j,s):
  old=self.state['jobs'].get(j,{})
  # A recovered candidate enters the ordinary semantic gate on the next
  # explicit controller resume, without entering the GPU correction branch.
  if old.get('recovered_from') and not old.get('report') and not old.get('owner_visual_approval') and old.get('status') in ('REVIEW_REQUIRED','BLOCKED','RECOVERING','TERRA_REVIEW'):
   rev=Path(old['revision'])
   if (rev/'generation-manifest.json').is_file():
    original=read(rev/'source/animation-spec.json')
    self.update(j,status='TERRA_REVIEW',revision=str(rev))
    r,rp=self.semantic(rev,f'{original["character"]}_{original["id"]}_{rev.name}')
    self.finalize_motion(j,original,rev,r,rp)
    return
  if old.get('status') in {'FAMILY_CANDIDATE','CANDIDATE_REVIEW_REQUIRED','REVIEW_REQUIRED','SEMANTIC_FAIL','TECHNICAL_FAIL','LOOP_REVIEW_REQUIRED','OWNER_APPROVED_NEEDS_LOOP','OWNER_APPROVED_FAMILY','OWNER_APPROVED_GAIT_PARTIAL','OWNER_REJECTED_HOLD'}:return
  p=self.out/s['character']/s['id'];existing=sorted(x for x in p.glob('r[0-9]*') if (x/'generation-manifest.json').is_file())
  # Only resume the exact revision recorded by this job, not a stale render
  # from an older character design or an unrelated correction.
  recorded_spec=Path(old.get('spec',''))
  interrupted=None
  if recorded_spec.is_file() and old.get('status') in ('BLOCKED','RENDERING','RECOVERING'):
   saved=read(recorded_spec)
   if saved['character']==s['character'] and saved['id']==s['id']:
    candidate=p/saved['revision']
    if not (candidate/'generation-manifest.json').is_file():
     if (candidate/'source/sprite-config.json').is_file() and (candidate/'source/phosphene-client-metadata.json').is_file():
      interrupted=candidate
     elif (candidate/'source/phosphene-job-receipt.json').is_file() or (candidate/'source/generation-failure.json').is_file():
      try:server_recovery.stage(candidate)
      except Exception as exc:raise RuntimeError('Prior server render needs explicit inspection: '+str(exc)+'; no blind retry') from exc
      interrupted=candidate
  if interrupted:
   rev=self.recover_render(j,interrupted)
   s=read(rev/'source/animation-spec.json')
  elif existing:
   rev=existing[-1]
  else:
   rev=self.generate(s,j)
  self.update(j,status='TERRA_REVIEW',revision=str(rev))
  r,rp=self.semantic(rev,f'{s["character"]}_{s["id"]}_{rev.name}')
  # Count existing immutable revisions conservatively, including interrupted attempts.
  while (not getattr(self,"_studio_single",False) and not read(rev/'generation-manifest.json').get('recovery_only') and failures(r) and corrections(r)
         and rev.name in ('r001','r002') and len(list(p.glob('r[0-9]*')))<1+self.state['policy']['extra_generations_per_asset']
         and not any(x.get('job')==j for x in self.state.get('owner_retry_records',{}).values())):
   self.update(j,status='CORRECTIVE_RETRY',report=rp,feedback=corrections(r))
   s=retry_spec(s,r,self.nextrev(s));rev=self.generate(s,j);self.update(j,status='TERRA_REVIEW',revision=str(rev));r,rp=self.semantic(rev,f'{s["character"]}_{s["id"]}_{rev.name}')
  self.finalize_motion(j,s,rev,r,rp)

 def safe(self,j,fn):
  if self.is_deferred(j):return
  if not getattr(self,'_studio_single',False):self.process_owner_reviews()
  if self.stop_requested():return
  self._budget_job=j
  try:fn()
  except local_qc.Rejected as exc:self.local_rejection(j,exc)
  except gate.Disabled as exc:self.update(j,status='POSE_TERA_DISABLED' if j.endswith('_pose') else 'BLOCKED',reason=str(exc))
  except chatgpt_pose.PoseFallbackError as exc:self.update(j,status='POSE_FALLBACK_HOLD',reason=str(exc))
  except budget.BudgetWait as exc:
   self.update(j,status='VALIDATION_BACKLOG' if exc.kind=='hourly' else 'TERA_REVISION_BUDGET',reason=str(exc),validation_pending=exc.pending or {'resume_existing':True},budget_wait=exc.kind)
  except circuit.ProviderWait as exc:
   self.update(j,status='BLOCKED',reason=str(exc),validation_pending=exc.pending or {'resume_existing':True})
  except ResourceHold as exc:self.update(j,status='PAUSED_PENDING',reason=str(exc))
  except ResourceWait as exc:
   self.update(j,status='RESOURCE_WAIT',reason=str(exc),resource_retry_at=(datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(minutes=5)).isoformat())
  except Exception as exc:
   self.update(j,status='PAUSED_PENDING' if self.stop_requested() and str(exc).startswith('Stop requested') else 'BLOCKED',reason=str(exc))


 def retry_animation(self,j,v,plan,report,note=""):
  """One CPU evidence/repair or render attempt; caller owns the durable retry record and worker lease."""
  if v.get('status')=='LOCAL_MOTION_FAIL' and v.get('motion_preflight_report'):
   report=read(v['motion_preflight_report'])
  if plan.get('historical_recovery'):
   item=plan['historical_recovery'];source=Path(v['revision']);rev=Path(item['revision']);sp=read(rev/'source/animation-spec.json')
   if not rev.is_relative_to(self.out) or rev.parent!=source.parent or recovery_first.signature(rev)!=recovery_first.signature(source) or recovery_first.signature(rev) is None:raise ValueError('Historical recovery reference compatibility changed')
   previous=read(item['report']);g=read(rev/'generation-manifest.json')
   if not any(x.get('role')=='video' and x.get('sha256')==g['video_sha256'] for x in previous.get('inputs',{}).get('files',[])):raise ValueError('Historical review not bound to source video')
   try:
    family=motion_finalizer.finalize(rev,sp,plausible_cycle)
    if motion_finalizer.verify(family)['kind']=='gait_partial':raise ValueError('Incomplete historical gait')
   except (ValueError,OSError,KeyError) as exc:
    self.update(j,reason='Historical revision recovery refused: '+str(exc)[:700]);return
   self.update(j,status='TERRA_REVIEW',revision=str(rev),report=None,family=None,semantic_policy=None,reason='Historical recovery: reviewing exact verified derivative; no new render')
   r,rp=self.semantic(rev,f'{sp["character"]}_{sp["id"]}_{rev.name}_recovery',enhanced=True,family=family)
   self.finalize_motion(j,sp,rev,r,rp);return
  if plan.get('validation_probe'):
   rev=Path(v['revision']);spec=read(rev/'source/animation-spec.json');g=read(rev/'generation-manifest.json');q=read(g['qa_report'])
   if any(x['status']=='FAIL' for x in q['checks']):
    self.update(j,status='TECHNICAL_FAIL',validation_pending=None,reason='Saved generation failed independent technical QC');return
   self.update(j,status='TERRA_REVIEW',reason='Validating saved render; no GPU regeneration')
   pending=v.get('validation_pending') or {};family=Path(pending['family']) if pending.get('family') else None
   if family and not family.is_relative_to(rev):raise ValueError('Pending review family outside revision')
   r,rp=self.semantic(rev,f'{spec["character"]}_{spec["id"]}_{rev.name}_backlog',enhanced=bool(pending.get('enhanced')),family=family)
   self.update(j,validation_pending=None,budget_wait=None)
   trim=bool(family and motion_finalizer.verify(family).get('temporal_trim'))
   self.finalize_motion(j,spec,rev,r,rp,trim_holds=True) if trim else self.finalize_motion(j,spec,rev,r,rp);return
  spec=read(v["spec"])
  if plan.get("evidence"):
   rev=Path(v["revision"]);spec=read(rev/"source/animation-spec.json")
   self.update(j,status="TERRA_REVIEW",reason="CPU evidence and deterministic repair before regeneration")
   family=None;trim=bool(plan['evidence'].get('trim_holds'))
   if plan['evidence'].get('admit_reviewed_playback'):
    self.finalize_motion(j,spec,rev,report,v['report'],trim_holds=trim)
    return
   try:
    candidate=motion_finalizer.finalize(rev,spec,plausible_cycle,trim_holds=True) if trim else motion_finalizer.finalize(rev,spec,plausible_cycle)
    if motion_finalizer.verify(candidate)['kind']!='gait_partial':family=candidate
   except (ValueError,OSError,KeyError) as exc:
    self.update(j,evidence_repair_result=str(exc)[:1000])
   if (plan['evidence']['explicit_endpoint_failure'] or trim) and family is None:
    self.update(j,status='SEMANTIC_FAIL',reason='Deterministic repair rejected incompatible endpoint; regenerate next',report=v.get('report'));return
   r,rp=self.semantic(rev,f'{spec["character"]}_{spec["id"]}_{rev.name}_evidence',enhanced=True,family=family)
   self.finalize_motion(j,spec,rev,r,rp,trim_holds=True) if trim else self.finalize_motion(j,spec,rev,r,rp);return
  if plan["review_only"]:
   rev=Path(v["revision"]);self.update(j,status="TERRA_REVIEW")
  else:
   if v.get("reason"):
    report.setdefault("checks",[]).append({"name":"Prior attempt outcome","status":"FAIL","evidence":[str(v["reason"])[:600]]})
   if v.get("issues"):
    report.setdefault("checks",[]).append({"name":"Technical QC","status":"FAIL","evidence":v["issues"]})
   spec=terra_retry.corrected(spec,report,note,plan["count"],strategy=plan.get("strategy")) if plan.get("strategy") else terra_retry.corrected(spec,report,note,plan["count"])
   self._retry_engine=plan["engine"]
   self.update(j,status="CORRECTIVE_RETRY",feedback=terra_retry.feedback(report),reason="Automatic Tera correction")
   rev=self.generate(spec,j)
   spec=read(rev/"source/animation-spec.json")
   self.update(j,status="TERRA_REVIEW",revision=str(rev))
  r,rp=self.semantic(rev,f'{spec["character"]}_{spec["id"]}_{rev.name}')
  self.finalize_motion(j,spec,rev,r,rp)
