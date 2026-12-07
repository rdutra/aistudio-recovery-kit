#!/usr/bin/env python3
"""Bounded unattended production for P-001. Candidate generation only; never publish."""
from pathlib import Path
import argparse,copy,datetime,fcntl,hashlib,json,os,subprocess,sys,time
from PIL import Image
import numpy as np
import cv2
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'tools/vision-validator'),str(ROOT/'tools/sprite-processor')]
import vision_validator as vv
from project_context import contextualize,load_profile
from review_animation_revision import build_request
from sprite_processor import matte,map_palette
from split_cycle_family import split_family,read_asset
from continuity import metrics
import generate_game_animation as ga
import build_animation_review as animation_review
import owner_review
from queue_overview import PRIORITY_ORDER, owner_order

def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def read(p):return json.loads(Path(p).read_text())
def write(p,d):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix(p.suffix+'.tmp');tmp.write_text(json.dumps(d,indent=2)+'\n');os.replace(tmp,p)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def alive(pid):
 try:os.kill(pid,0);return True
 except ProcessLookupError:return False
def failures(report):return [x for x in report.get('checks',[]) if x['status']=='FAIL']
def corrections(report):
 return list(dict.fromkeys(x['corrective_generation_instructions'].strip() for x in failures(report) if x.get('corrective_generation_instructions','').strip()))
def gate_pose(report,standing=False,rear=False):
 critical={'character_identity','adult_anatomical_proportions','facial_structure','hairstyle_and_accessories','clothing_and_distinguishing_graphics','view_direction','starting_pose_and_action_compatibility','missing_or_deformed_limbs','unexpected_props','illustrated_style_fidelity','character_specific_color_placement','seated_pose_contact_and_prop_ownership'}
 if standing:critical.remove('seated_pose_contact_and_prop_ownership');critical.add('standing_pose_contact_and_orientation')
 if rear:critical.discard('facial_structure')
 checks={x['name']:x for x in report.get('checks',[])}
 return not failures(report) and all(n in checks and checks[n]['status']=='PASS' and checks[n]['confidence']>=.75 for n in critical)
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
def plausible_cycle(c,n):
 return 1<=c['start']<c['end_exclusive']<n-1 and c['score']<=.5 and .5<=c['seam_ratio']<=1.8

class Controller:
 def __init__(self,b,wait):
  self.b=b.resolve();self.d=self.b/'anthropos-production-20261206';self.profile=self.b/'terra-art-profile-v001/profile.json';self.profile_data,_=load_profile(self.profile)
  self.out=ROOT/'outputs/animations-anthropos-production-20261206';self.reviews=ROOT/'outputs/terra-qa-anthropos-20261206';self.run=self.d/'unattended-v001';self.run.mkdir(exist_ok=True)
  self.statepath=self.run/'status.json';self.state=read(self.statepath) if self.statepath.exists() else {'started':now(),'jobs':{},'h3_attempts':0,'pose_attempts':0,'production_approval':False}
  self.wait=wait;self.palette=read(self.profile.parent/self.profile_data['palette']['path'])['colors'];self.P=sys.executable;self.manifest=read(self.d/'production-manifest.json')
  self.state['policy']={'extra_generations_per_asset':1,'max_new_h3':64,'max_new_pose':16,'provider_timeout_seconds':240,'candidate_only':True}
 def update(self,j,**kw):
  self.state['jobs'].setdefault(j,{}).update(kw,updated=now());self.state['updated']=now();write(self.statepath,self.state);print(now(),j,kw,flush=True)
  # Refresh after each completed export, QA decision, or controller boundary.
  # Review UI failure must not block production or replace job status.
  if j=='_controller' or kw.get('status') in {'TERRA_REVIEW','FAMILY_CANDIDATE','CANDIDATE_REVIEW_REQUIRED','REVIEW_REQUIRED','SEMANTIC_FAIL','TECHNICAL_FAIL','LOOP_REVIEW_REQUIRED','BLOCKED','RENDERING','PAUSED_PENDING'}:
   try:animation_review.build(self.b)
   except Exception as exc:print(now(),'HTML_REVIEW_WARNING',str(exc),flush=True)

 def command(self,cmd,log,timeout):
  log.parent.mkdir(parents=True,exist_ok=True)
  with log.open('w') as f:return subprocess.run([str(x) for x in cmd],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=timeout).returncode
 def semantic(self,rev,name,pose=False):
  # Adopt already completed reports for exact matching immutable revision. Never use failed transport as artistic failure.
  for p in sorted(self.reviews.glob(name+'*/terra/visual-validation-report.json'),reverse=True):
   r=read(p)
   # Verify candidate identity using actual attachment hashes, not filename alone.
   req=read(p.parent.parent/'request.json')
   candidate=rev/'candidate.png' if pose else rev/'contact_sheet.png'
   if not pose and (rev/'generation-manifest.json').exists():candidate=Path(read(rev/'generation-manifest.json')['sprite_revision'])/'contact_sheet.png'
   if candidate and candidate.is_file() and any(x.get('path')==str(candidate.resolve()) and x.get('sha256')==sha(candidate) for x in r['inputs']['files']) and req['specification'].get('art_context',{}).get('profile_sha256')==sha(self.profile):
    return r,str(p)
  dest=self.reviews/(name+'_auto_'+datetime.datetime.now().strftime('%Y%m%d%H%M%S%f'));dest.mkdir(parents=True)
  req=build_request(self.profile,rev,dest,pose)
  path=dest/'request.json';write(path,req)
  try:r=vv.run(path,dest/'terra',provider_name='codex_cli',model='gpt-6.1-terra',timeout=240)
  except Exception as exc:
   write(dest/'review-blocked.json',{'status':'REVIEW_REQUIRED','reason':str(exc)});raise
  return r,str(dest/'terra/visual-validation-report.json')
 def nextrev(self,s):
  p=self.out/s['character']/s['id'];return 'r%03d'%(max([0]+[int(x.name[1:]) for x in p.glob('r[0-9]*') if x.name[1:].isdigit()])+1)
 def generate(self,s,j):
  if (self.run/'STOP').exists():raise RuntimeError('Stop requested; no new generation')
  if self.state['h3_attempts']>=self.state['policy']['max_new_h3']:raise RuntimeError('H3 budget exhausted')
  s=copy.deepcopy(s);s['revision']=self.nextrev(s);p=self.run/'specs'/f'{j}_{s["revision"]}.json';write(p,s)
  self.state['h3_attempts']+=1;self.update(j,status='RENDERING',spec=str(p),revision=s['revision'],family=None,owner_visual_approval=False)
  dest=self.out/s['character']/s['id']/s['revision']
  rc=self.command([self.P,ROOT/'tools/game-animation/generate_game_animation.py',p,'--output-root',self.out],self.run/'logs'/f'{j}_{s["revision"]}.log',3900)
  if rc>1 or not (dest/'generation-manifest.json').is_file():raise RuntimeError('Generation infrastructure failure; inspect log; no blind retry')
  return dest
 def finalize_motion(self,j,s,rev,r,rp,owner_approved=False):
  g=read(rev/'generation-manifest.json'); sprite=Path(g['sprite_revision']);q=read(g['qa_report']); m=read(sprite/'manifest.json')
  tech_fail=[x['name'] for x in q['checks'] if x['status']=='FAIL']
  if tech_fail:self.update(j,status='TECHNICAL_FAIL',revision=str(rev),issues=tech_fail,report=rp);return
  if failures(r) and not owner_approved:self.update(j,status='SEMANTIC_FAIL',revision=str(rev),report=rp);return
  if not owner_approved and not gate_motion(r):self.update(j,status='REVIEW_REQUIRED',revision=str(rev),report=rp,reason='Unresolved semantic evidence; do not automatically approve');return
  if s['loop_behavior']=='loop':
   family=sprite.parent/(sprite.name+'_auto_family')
   if not family.exists():
    candidates=[c for c in m.get('loop_selection',{}).get('candidates',[]) if plausible_cycle(c,m['animation']['frame_count'])]
    errors=[]
    for c in candidates[:3]:
     try:
      f=family.with_name(family.name+f'_{c["start"]}_{c["end_exclusive"]}')
      if f.exists():continue
      split_family(sprite,f,c['start'],c['end_exclusive'],clip_prefix='walk' if s['action']=='walking' else 'motion');family=f;break
     except Exception as exc:errors.append(str(exc))
    else:self.update(j,status='OWNER_APPROVED_NEEDS_LOOP' if owner_approved else 'LOOP_REVIEW_REQUIRED',revision=str(rev),report=rp,reason='No safely split cycle',errors=errors);return
   if not (family/'family_manifest.json').is_file():self.update(j,status='LOOP_REVIEW_REQUIRED',revision=str(rev),report=rp);return
   self.update(j,status='FAMILY_CANDIDATE',revision=str(rev),report=rp,family=str(family),reason='Exact internal handoffs; continuous playback and canonical neutral still need review');return
  # One-shot endpoints: compare to the exact canonical pose cells mapped to this palette.
  endpoints=[]
  for key,filename in [('starting_image','first_frame_rgba.png'),('end_image','last_frame_rgba.png')]:
   ref=np.array(Image.open(s[key]).convert('RGBA'))
   actual=np.array(Image.open(sprite/filename).convert('RGBA'))
   if ref.shape!=actual.shape:raise ValueError('Endpoint registration shape mismatch')
   ref[:,:,:3]=map_palette(ref[:,:,:3],ref[:,:,3],self.palette)
   mm=metrics(actual,ref);endpoints.append({'endpoint':key,**mm})
  self.update(j,status='CANDIDATE_REVIEW_REQUIRED',revision=str(rev),report=rp,endpoint_metrics=endpoints,reason='Playback and exact external handoff require review')
 def animation(self,j,s):
  old=self.state['jobs'].get(j,{})
  if old.get('status') in {'FAMILY_CANDIDATE','CANDIDATE_REVIEW_REQUIRED','REVIEW_REQUIRED','SEMANTIC_FAIL','TECHNICAL_FAIL','LOOP_REVIEW_REQUIRED','OWNER_APPROVED_NEEDS_LOOP','OWNER_APPROVED_FAMILY','OWNER_REJECTED_HOLD'}:return
  p=self.out/s['character']/s['id'];existing=sorted(x for x in p.glob('r[0-9]*') if (x/'generation-manifest.json').is_file())
  rev=existing[-1] if existing else self.generate(s,j)
  self.update(j,status='TERRA_REVIEW',revision=str(rev))
  r,rp=self.semantic(rev,f'{s["character"]}_{s["id"]}_{rev.name}')
  if failures(r) and corrections(r) and len(list(p.glob('r[0-9]*')))<2 and rev.name=='r001':
   self.update(j,status='CORRECTIVE_RETRY',report=rp,feedback=corrections(r))
   s=retry_spec(s,r,self.nextrev(s));rev=self.generate(s,j);self.update(j,status='TERRA_REVIEW',revision=str(rev));r,rp=self.semantic(rev,f'{s["character"]}_{s["id"]}_{rev.name}')
  self.finalize_motion(j,s,rev,r,rp)
 def process_owner_reviews(self):
  if (self.run/'STOP').exists():return
  reviews=owner_review.ledger(self.d).get('reviews',{})
  processed=self.state.setdefault('owner_reviews_processed',{})
  retries=self.state.setdefault('owner_retry_records',{})
  # Approvals are CPU-only. Newest rejection first.
  order=owner_order(reviews)
  for jid,r in order:
   if (self.run/'STOP').exists():return
   rid=owner_review.decision_id(r)
   if rid in processed or not owner_review.valid(r):continue
   v=self.state['jobs'].get(jid,{})
   target=Path(r['artifact']);decision=r['decision'];record=retries.get(rid)
   try:
    current=owner_review.current_artifact(self.d,jid)
    if record:
     candidate=Path(record['target'])
     if not (candidate/'generation-manifest.json').is_file():
      # Never blindly repeat an interrupted/failed owner retry.
      if v.get('status')=='PAUSED_PENDING':
       retries.pop(rid);write(self.statepath,self.state);continue
      raise ValueError('Owner correction was started but has no complete export; inspect generation log')
     target=candidate
    elif current!=target:
     if decision=='VISUAL_REJECTED' and v.get('status') in ('SEMANTIC_FAIL','TECHNICAL_FAIL') and current.parent==target.parent and current.name>target.name:
      # A newer automatically-generated revision already failed QA. Use prior owner note as guidance, not as a review of that revision.
      target=current
     else:
      processed[rid]={'job':jid,'result':'STALE_REVIEW','current':str(current)};write(self.statepath,self.state);continue
    if decision=='VISUAL_APPROVED':
     if (target/'family_manifest.json').is_file():
      if not all(read(target/'family_manifest.json')['boundary_checks'].values()):raise ValueError('Family boundary checks failed')
      self.update(jid,status='OWNER_APPROVED_FAMILY',owner_review_id=rid,owner_visual_approval=True,reason='Owner-approved playback and exact internal family handoffs; external Godot integration still pending')
     else:
      sp=Path(v.get('spec',''));spec=read(sp);rp=v.get('report');report=read(rp) if rp and Path(rp).is_file() else {'checks':[]}
      self.finalize_motion(jid,spec,target,report,rp,owner_approved=True)
      self.update(jid,owner_review_id=rid,owner_visual_approval=True,owner_approved_artifact=str(target))
     processed[rid]={'job':jid,'result':'APPROVAL_PROCESSED','artifact':str(target),'technical_status':self.state['jobs'][jid]['status']}
    else:
     if (target/'family_manifest.json').is_file():
      source=Path(v.get('revision',''))
      if not (source/'generation-manifest.json').is_file():raise ValueError('Legacy family correction requires a source animation specification; manual redesign needed')
      target=source
     if not record:
      if sum(x['job']==jid for x in retries.values())>=2:
       self.update(jid,status='OWNER_REJECTED_HOLD',reason='Two owner-directed correction attempts used; redesign required')
       processed[rid]={'job':jid,'result':'RETRY_LIMIT'};write(self.statepath,self.state);continue
      if self.state['h3_attempts']>=self.state['policy']['max_new_h3']:raise ValueError('H3 budget exhausted')
      original=read(Path(v['spec']));rp=v.get('report');report=read(rp) if rp and Path(rp).is_file() else {'checks':[]}
      notes=corrections(report)
      if jid in ('father_walk_front','father_walk_back') and not notes:raise ValueError('Walking rejection needs actionable correction')
      spec=owner_review.corrected_spec(original,r,notes)
      ga.validate_spec(spec)
      next_target=self.out/spec['character']/spec['id']/self.nextrev(spec)
      retries[rid]={'job':jid,'target':str(next_target),'reviewed_artifact':r['artifact'],'started':now(),'spec':spec}
      write(self.statepath,self.state)
      self.update(jid,status='CORRECTIVE_RETRY',owner_review_id=rid,feedback=[r['note'],*notes])
      if (self.run/'STOP').exists():
       retries.pop(rid);write(self.statepath,self.state);return
      target=self.generate(spec,jid)
     else:spec=record['spec']
     self.update(jid,status='TERRA_REVIEW',revision=str(target))
     report,rp=self.semantic(target,f'{spec["character"]}_{spec["id"]}_{target.name}')
     self.finalize_motion(jid,spec,target,report,rp)
     processed[rid]={'job':jid,'result':'CORRECTION_RENDERED','artifact':str(target),'technical_status':self.state['jobs'][jid]['status']}
    write(self.statepath,self.state)
   except Exception as exc:
    if (self.run/'STOP').exists() and str(exc).startswith('Stop requested'):
     retries.pop(rid,None);write(self.statepath,self.state);return
    processed[rid]={'job':jid,'result':'REVIEW_ACTION_BLOCKED','reason':str(exc)}
    self.update(jid,owner_review_id=rid,owner_action_blocked=str(exc))
   try:animation_review.build(self.b)
   except Exception as exc:print(now(),'HTML_REVIEW_WARNING',str(exc),flush=True)
 def safe(self,j,fn):
  self.process_owner_reviews()
  if (self.run/'STOP').exists():return
  try:fn()
  except Exception as exc:
   self.update(j,status='PAUSED_PENDING' if (self.run/'STOP').exists() and str(exc).startswith('Stop requested') else 'BLOCKED',reason=str(exc))
 def pose_candidate(self,j,folder):
  if (self.run/'STOP').exists():raise RuntimeError('Stop requested; no new generation')
  if self.state['pose_attempts']>=self.state['policy']['max_new_pose']:raise RuntimeError('Pose budget exhausted')
  self.state['pose_attempts']+=1;self.update(j,status='POSE_RENDERING',folder=str(folder))
  cmd=[self.P,ROOT/'tools/gpu-job-scheduler/gpu_job_scheduler.py','--wait-timeout','3600','--',ROOT/'tools/mflux-client/.venv/bin/mflux-generate-flux2','--model','flux2-klein-4b','--quantize','4','--low-ram','--mlx-cache-limit-gb','4','--width','512','--height','640','--steps','4','--seed',str(63200+self.state['pose_attempts']),'--prompt-file',folder/'prompt.txt','--image',folder/'reference.png','0.65','--output',folder/'candidate.png']
  if self.command(cmd,self.run/'logs'/f'{j}_{folder.name}.log',3900) or not (folder/'candidate.png').is_file():raise RuntimeError('Local pose generation failed')
 def register_pose(self,j,folder,character):
  dest=self.run/'registered'/(folder.name+'_'+datetime.datetime.now().strftime('%Y%m%d%H%M%S%f'));dest.mkdir(parents=True,exist_ok=False)
  pose_request=read(folder/'request.json');standing=pose_request['pose'].startswith('standing_');rear='rear' in pose_request['view'] or pose_request['view']=='back'
  reference_view='back' if rear and standing else 'front' if standing else 'right'
  ref=Image.open(self.b/'references-despilled'/f'{character}_{reference_view}.png').convert('RGBA')
  source=Image.open(folder/'candidate.png').convert('RGB');rgb,alpha=matte(np.array(source),{'chroma_rgb':[0,255,0],'matte':{'method':'screen_v2','min_green':135,'green_excess':45,'exact_color_distance':8,'min_component_area':4,'thin_feature_span':8,'spill_excess':30,'spill_limit':12}})
  rgba=Image.fromarray(np.dstack([rgb,alpha]));bbox=rgba.getbbox()
  if not bbox or bbox[0]<3 or bbox[1]<3 or bbox[2]>source.width-3 or bbox[3]>source.height-3:raise ValueError('Pose background/clipping failed')
  if standing:
   rb=ref.getbbox();scale=(rb[3]-rb[1])/(bbox[3]-bbox[1]);x=(bbox[0]+bbox[2])/2;y=bbox[3]
   tx=192-scale*x;ty=521-scale*y
   if not .45<=scale<=1.8:raise ValueError('Standing view scale out of bounds')
   transformed=[scale*bbox[0]+tx,scale*bbox[1]+ty,scale*bbox[2]+tx,scale*bbox[3]+ty]
   if min(transformed[0],transformed[1])<4 or transformed[2]>380 or transformed[3]>572:raise ValueError('Standing view would clip')
   registered=cv2.warpAffine(np.array(rgba),np.float32([[scale,0,tx],[0,scale,ty]]),(384,576),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=(0,0,0,0))
   registered[:,:,:3]=map_palette(registered[:,:,:3],registered[:,:,3],self.palette)
   p=dest/'registered.png';Image.fromarray(registered).save(p);write(dest/'registration.json',{'scale':scale,'ground':[192,521],'source_sha256':sha(folder/'candidate.png'),'candidate_sha256':sha(p),'method':'uniform standing-height and bottom center registration; ground contact subject to semantic review','approval':'PROVISIONAL'})
   req=build_request(self.profile,folder,dest,True);req['asset_id']+='-registered';req['assets'].append({'path':str(p),'role':'registered_candidate','label':'Provisional three-quarter standing cell, registered to original height and planted ground anchor'})
   req['specification']['registration']=read(dest/'registration.json');rp=dest/'registered-request.json';write(rp,req)
   rr=vv.run(rp,dest/'terra-registered',provider_name='codex_cli',model='gpt-6.1-terra',timeout=240)
   if not gate_pose(rr,standing=True,rear=rear):raise ValueError('Registered standing view did not clear critical semantic pose gates')
   return p,None
  for n,im in [('standing',ref),('candidate',rgba)]:
   bg=Image.new('RGBA',im.size,(70,70,70,255));bg.alpha_composite(im);bg.convert('RGB').save(dest/(n+'.png'))
  # Ask Terra only for coordinate estimates, then enforce local geometric bounds. No inferred exact anatomy.
  schema={'type':'object','additionalProperties':False,'required':['usable','reason','reference_head_height','candidate_head_height','candidate_foot_x','candidate_foot_y','candidate_hip_x','candidate_hip_y'],'properties':{'usable':{'type':'boolean'},'reason':{'type':'string'},**{k:{'type':'number'} for k in ('reference_head_height','candidate_head_height','candidate_foot_x','candidate_foot_y','candidate_hip_x','candidate_hip_y')}}}
  sp=dest/'landmarks.schema.json';write(sp,schema)
  prompt=f'Image 1 standing reference is {ref.width}x{ref.height} pixels. Image 2 seated candidate is {rgba.width}x{rgba.height}. Return approximate ORIGINAL image pixel coordinates, top-left origin. Measure visible head crown-to-chin heights (exclude neck), candidate midpoint between both planted feet at sole baseline, and candidate seated hip/pelvis center. Do not use tools. If hidden, inconsistent anatomy, ambiguous foot contact, or uncertain coordinates, usable=false. This is only provisional pose registration.'
  data,trace=vv.CodexCLIProvider().evaluate(prompt,[dest/'standing.png',dest/'candidate.png'],sp,180,'gpt-6.1-terra');write(dest/'landmarks.json',data);(dest/'landmark-trace.txt').write_text(trace)
  if not data['usable']:raise ValueError('Terra could not identify reliable registration landmarks: '+data['reason'])
  rh,ch=data['reference_head_height'],data['candidate_head_height'];x,y=data['candidate_foot_x'],data['candidate_foot_y'];hx,hy=data['candidate_hip_x'],data['candidate_hip_y']
  if not (45<=rh<=130 and 30<=ch<=200 and bbox[0]<=x<=bbox[2] and abs(y-bbox[3])<=16 and bbox[0]<=hx<=bbox[2] and bbox[1]<hy<y):raise ValueError('Landmark geometry invalid')
  scale=rh/ch;tx=192-scale*x;ty=521-scale*y
  if not .45<=scale<=1.8:raise ValueError('Estimated head scale outside safety bound')
  transformed=[scale*bbox[0]+tx,scale*bbox[1]+ty,scale*bbox[2]+tx,scale*bbox[3]+ty]
  if min(transformed[0],transformed[1])<4 or transformed[2]>380 or transformed[3]>572:raise ValueError('Registered candidate would clip')
  registered=cv2.warpAffine(np.array(rgba),np.float32([[scale,0,tx],[0,scale,ty]]),(384,576),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=(0,0,0,0))
  registered[:,:,:3]=map_palette(registered[:,:,:3],registered[:,:,3],self.palette)
  hip=[scale*hx+tx,scale*hy+ty]
  if not 320<=hip[1]<=420:raise ValueError('Seated hip height inconsistent with expected chair contact')
  p=dest/'registered.png';Image.fromarray(registered).save(p);write(dest/'registration.json',{'scale':scale,'ground':[192,521],'hip':hip,'source_sha256':sha(folder/'candidate.png'),'candidate_sha256':sha(p),'landmarks_are_estimates':True,'approval':'PROVISIONAL'})
  # Second contextual review sees actual processed candidate, not just raw art.
  req=build_request(self.profile,folder,dest,True);req['asset_id']+='-registered';req['assets'].append({'path':str(p),'role':'registered_candidate','label':'Provisional 384x576 palette-mapped pose at ground anchor (192,521)'})
  req['specification']['registration']=read(dest/'registration.json');rp=dest/'registered-request.json';write(rp,req)
  rr=vv.run(rp,dest/'terra-registered',provider_name='codex_cli',model='gpt-6.1-terra',timeout=240)
  if not gate_pose(rr,rear=rear):raise ValueError('Registered candidate did not clear critical semantic pose gates')
  return p,hip
 def pose(self,j,folder):
  state=self.state['jobs'].get(j,{})
  if state.get('status')=='PROVISIONAL_ENDPOINT' and Path(state['path']).is_file():return
  if not (folder/'candidate.png').is_file():self.pose_candidate(j,folder)
  for attempt in range(2):
   req=read(folder/'request.json');standing=req['pose'].startswith('standing_');rear='rear' in req['view'] or req['view']=='back'
   self.update(j,status='TERRA_POSE_REVIEW',folder=str(folder))
   r,rp=self.semantic(folder,folder.name+'_pose',True)
   if gate_pose(r,standing=standing,rear=rear):
    try:
     p,hip=self.register_pose(j,folder,j.split('_')[0]);self.update(j,status='PROVISIONAL_ENDPOINT',path=str(p),hip=hip,report=rp);return
    except Exception as exc:
     reason=str(exc);advice=('Correct the independent full-body three-quarter standing viewpoint; preserve planted feet, height and clothing.' if standing else 'Correct the full-body seated geometry and preserve planted feet, head scale, hip contact, and visible limbs.')+' '+reason
   else:
    advice=' '.join(corrections(r))
    if not advice:self.update(j,status='POSE_REVIEW_REQUIRED',report=rp,reason='Critical pose checks uncertain without actionable correction');return
   if attempt==1:self.update(j,status='POSE_REVIEW_REQUIRED',report=rp,reason='Pose retry budget reached');return
   retry=self.run/'pose-retries'/f'{j}_r002';retry.mkdir(parents=True,exist_ok=True)
   for f in ('reference.png','request.json'):
    (retry/f).write_bytes((folder/f).read_bytes())
   (retry/'prompt.txt').write_text((folder/'prompt.txt').read_text()+'\nCorrect only these visual issues: '+advice[:1500])
   if not (retry/'candidate.png').is_file():self.pose_candidate(j,retry)
   folder=retry
 def endpoint(self,char,pose):
  if pose.startswith('standing_'):
   view=pose.removeprefix('standing_');p=self.b/'references-despilled'/f'{char}_{view}.png'
   if p.is_file():return p
  state=self.state['jobs'].get(f'{char}_{pose}_pose',{})
  if state.get('status')!='PROVISIONAL_ENDPOINT':raise ValueError('Uncleared endpoint: '+char+' '+pose)
  return Path(state['path'])
 def dependent(self,j):
  char=j['character'];a=self.endpoint(char,j['from_pose']);z=self.endpoint(char,j['to_pose'])
  if j['from_pose'].startswith('seated') and j['to_pose'].startswith('seated') and a!=z:
   hips=[self.state['jobs'][f'{char}_{pose}_pose']['hip'] for pose in (j['from_pose'],j['to_pose'])]
   if abs(hips[0][0]-hips[1][0])>35 or abs(hips[0][1]-hips[1][1])>20:raise ValueError('Seated pelvis anchors incompatible')
  template=read(self.d/'specs/father_walk_front.json');s=copy.deepcopy(template);action=j['action'];loop=a==z and not j.get('one_shot',False)
  s.update(id=j['id'].removeprefix(char+'_')+'_h3',character=char,starting_image=str(a),end_image=str(z),starting_pose=j['from_pose'],orientation=j['from_pose']+' to '+j['to_pose']+'; fixed camera',action=action,movement_mode='in_place',loop_behavior='loop' if loop else 'one_shot',intended_endpoint=j['to_pose'])
  s['character_references']=[{'path':str(self.b/'references-despilled'/f'{char}_{v}.png'),'role':'identity_reference','notes':'Approved illustration'} for v in ('front','back','right')]
  s['camera']['view']='fixed orthographic view'
  notes={'seated_typing':'Subtle alternating fingers and wrist motion on invisible keyboard; pelvis and feet fixed, small blinks and breathing.','talking_gesturing':'Quiet adult conversation, small mouth/head/shoulder movements, restrained gestures; feet and seat contact fixed.','turning':'Smooth natural torso/head turn from exact first pose to exact last pose, consistent scale and limb lengths; keep hips fixed if seated.','standing_up':'Natural seated-to-standing weight shift, lean slightly forward, extend knees and hips, planted feet, no sliding or chair movement.'}
  s['motion_notes']=(j.get('motion_prompt') or notes.get(action,'Natural restrained motion between supplied poses.'))+' Preserve flat graphic-novel style, exact character costume, no camera or background motion. No furniture or added props.'
  s['generation']['seed']=64000+next(i for i,x in enumerate(self.manifest['jobs']) if x['id']==j['id'])
  if not loop:s['output_requirements'].pop('loop_selection',None)
  else:s['output_requirements']['loop_selection']={'mode':'rank','min_seconds':.8 if action=='walking' else 1.0,'max_seconds':1.6 if action=='walking' else 2.5,'guard_frames':2 if action=='walking' else 1}
  self.animation(j['id'],s)
 def ambient(self,j):
  folder=self.d/'ambient-candidates-r001'/j['id'];m=read(folder/'ambient-manifest.json')
  if not all(Path(f['path']).is_file() and sha(f['path'])==f['sha256'] for f in m['files']):raise ValueError('Ambient output integrity failure')
  if not (folder/'contact_sheet.png').is_file():
   self.update(j['id'],status='NATIVE_REUSE_PLANNED',manifest=str(folder/'ambient-manifest.json'),reason='Native scene/UI controls require integration and playback review');return
  dest=self.reviews/(j['id']+'_auto_'+datetime.datetime.now().strftime('%Y%m%d%H%M%S%f'));dest.mkdir(parents=True)
  req={'schema_version':'1.0','asset_id':j['id'],'task_type':'scene_art','references':[{'path':str(self.profile.parent/'anthropos-scene.png'),'role':'approved_environment_style','label':'Anthropos illustrated reference'},{'path':str(self.profile.parent/'palette-swatches.png'),'role':'palette_reference','label':'Character palette for style context only; ambient colors derived from environment'}],'assets':[{'path':str(folder/'contact_sheet.png'),'role':'ambient_contact_sheet','label':'Isolated layer evidence across four time samples, not complete rendered environment'}],'specification':{'art_context':{'style':self.profile_data['style'],'profile_sha256':sha(self.profile)},'action':j['motion_prompt'],'scope':'Review only the intended isolated overlay. No camera, composition or narrative changes. Still samples do not prove playback.'},'additional_checks':['ambient_restraint','source_geometry_preservation','no_unintended_narrative_cues']}
  path=dest/'request.json';write(path,req);r=vv.run(path,dest/'terra',provider_name='codex_cli',model='gpt-6.1-terra',timeout=240)
  self.update(j['id'],status='SEMANTIC_FAIL' if failures(r) else 'CANDIDATE_REVIEW_REQUIRED',manifest=str(folder/'ambient-manifest.json'),report=str(dest/'terra/visual-validation-report.json'))
 def existing_family(self,j):
  source=Path(j['source']);family=Path(j['family']);m=read(family/'family_manifest.json')
  if not all(m['boundary_checks'].values()):raise ValueError('Existing family internal boundaries failed')
  r,rp=self.semantic(source,'father_walk_right_existing')
  self.update(j['id'],status='SEMANTIC_FAIL' if failures(r) else 'FAMILY_CANDIDATE',report=rp,family=str(family),reason='Reused existing right walk without new generation; canonical external handoff and playback pending')
 def adopt_manual_endpoints(self):
  file=self.d/'manual-endpoints-v001/manual-endpoints.json'
  if not file.is_file():return set()
  selected=set()
  for j,entry in read(file)['endpoints'].items():
   path=Path(entry['path'])
   if sha(path)!=entry['sha256']:raise ValueError('Manual endpoint hash mismatch: '+j)
   a=np.array(Image.open(path).convert('RGBA'))
   if a.shape!=(576,384,4) or not np.isin(a[:,:,3],[0,255]).all() or np.any(a[a[:,:,3]==0,:3]):raise ValueError('Invalid manual endpoint geometry: '+j)
   if not set(map(tuple,a[a[:,:,3]>0,:3]))<=set(map(tuple,self.palette)):raise ValueError('Invalid manual endpoint palette: '+j)
   self.update(j,status='PROVISIONAL_ENDPOINT',path=str(path),hip=entry['hip'],manual_source=str(file),reason='User-designated seated reference; registered candidate, not publication approval')
   selected.add(j)
  return selected
 def main(self):
  self.update('_controller',status='WAITING_FOR_EXISTING_BATCHES',pids=self.wait)
  while any(alive(p) for p in self.wait):
   if (self.run/'STOP').exists():
    self.update('_controller',status='STOPPED',production_approval=False);return
   time.sleep(30)
  self.manifest=read(self.d/'production-manifest.json')
  self.update('_controller',status='RUNNING',manifest_revision=self.manifest.get('revision'),job_count=len(self.manifest['jobs']))
  manual=self.adopt_manual_endpoints()
  for j in self.manifest['jobs']:
   if j.get('kind')=='native_mirror':
    family=Path(j['source_family'])
    f=read(family/'family_manifest.json')
    if not all(f['boundary_checks'].values()):raise ValueError('Mirrored source family boundary failure: '+j['id'])
    self.update(j['id'],status='NATIVE_REUSE_PLANNED',source_job=j['source_job'],source_family=str(family),flip_h=True,mirror_axis=j['mirror_axis'],reason='Reuse right-facing start/loop/stop clips via Godot horizontal flip; no separate generation')

  self.process_owner_reviews()
  # Explicit seated branch priority; completed animations retain their previous revision.
  priority_order=PRIORITY_ORDER
  priority_ids=set()
  jobs={j['id']:j for j in self.manifest['jobs']}
  for jid in priority_order:
   if (self.run/'STOP').exists():break
   j=jobs.get(jid)
   if j and any(f"{j['character']}_{j[k]}_pose" in manual for k in ('from_pose','to_pose')):
    priority_ids.add(jid);self.safe(jid,lambda j=j:self.dependent(j))
  for j in self.manifest['jobs']:
   if (self.run/'STOP').exists():break
   if self.state['jobs'].get(j['id'],{}).get('status') in ('CANDIDATE_REVIEW_REQUIRED','NATIVE_REUSE_PLANNED','FAMILY_CANDIDATE','OWNER_APPROVED_FAMILY','SEMANTIC_FAIL'):continue
   if j.get('kind')=='ambient':self.safe(j['id'],lambda j=j:self.ambient(j))
   if j.get('kind')=='existing_family':self.safe(j['id'],lambda j=j:self.existing_family(j))
  for j in self.manifest['jobs']:
   if (self.run/'STOP').exists():break
   if j['id'] in manual or self.state['jobs'].get(j['id'],{}).get('status') in ('POSE_REVIEW_REQUIRED','PROVISIONAL_ENDPOINT','BLOCKED'):continue
   if j['id'].endswith('_pose'):self.safe(j['id'],lambda j=j:self.pose(j['id'],self.d/'pose-candidates'/j['id'].removesuffix('_pose')))
  for j in self.manifest['jobs']:
   if (self.run/'STOP').exists():break
   if 'spec' in j:self.safe(j['id'],lambda j=j:self.animation(j['id'],read(j['spec'])))
  for priority in ('required','transition','enhancement'):
   for j in self.manifest['jobs']:
    if (self.run/'STOP').exists():break
    if manual and j['id'] in priority_ids:continue
    if 'from_pose' in j and j.get('priority','required')==priority:self.safe(j['id'],lambda j=j:self.dependent(j))
  self.process_owner_reviews()
  self.update('_controller',status='STOPPED' if (self.run/'STOP').exists() else 'FINISHED_CANDIDATES',production_approval=False)

def main():
 p=argparse.ArgumentParser();p.add_argument('--base',type=Path,required=True);p.add_argument('--wait-pids',type=int,nargs='*',default=[]);p.add_argument('--dry-run',action='store_true');a=p.parse_args()
 c=Controller(a.base,a.wait_pids)
 if a.dry_run:
  print(json.dumps({'jobs':len(c.manifest['jobs']),'policy':c.state['policy'],'profile':str(c.profile),'wait_pids':c.wait},indent=2));return
 with (c.run/'controller.lock').open('w') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);c.main()
if __name__=='__main__':main()
