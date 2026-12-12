"""CPU-only measurements on registered frames. Never certifies semantic quality.
Conservative hard gates only for explicit stationary, planted standing idles.
All other actions receive diagnostic measurements, not idle thresholds.
"""
import hashlib,json,re,sys
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'sprite-processor'))
from split_cycle_family import read_asset
from continuity import metrics
VERSION='motion-preflight-v1'
class Rejected(RuntimeError):
 def __init__(self,revision,path,report):
  self.revision=str(revision);self.path=str(path);self.report=report
  super().__init__('Local CPU validation failed: '+', '.join(c['name'] for c in report['checks'] if c['status']=='FAIL'))
class IntegrityError(ValueError):pass
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def enabled(m):return m.get('retry_policy',{}).get('deterministic_motion_preflight') is True

def standing_idle(spec):
 if spec.get('action')!='idle' or spec.get('loop_behavior')!='loop' or spec.get('movement_mode')=='travel':return False
 pose=str(spec.get('starting_pose','')).lower();notes=str(spec.get('motion_notes','')).lower()
 return 'standing' in pose and 'seated' not in pose and bool(re.search(r'feet (?:fixed|planted)|soles remain planted|planted feet|both boots planted|stationary standing|keep both feet',notes))

def bbox(mask):
 y,x=np.where(mask)
 if not len(x):raise ValueError('Empty foreground')
 return np.array([x.min(),y.min(),x.max()+1,y.max()+1],dtype=float)
def iou(a,b):return float(np.count_nonzero(a&b)/max(1,np.count_nonzero(a|b)))
def sustained(rows,predicate,fps):
 # Require at least 0.25 seconds of consecutive evidence; an isolated sample
 # is not sufficient to declare an action defective.
 need=max(3,int(np.ceil(.25*fps)));runs=[];start=None
 for i,r in enumerate(rows+[None]):
  if r is not None and predicate(r):
   if start is None:start=i
  elif start is not None:
   if i-start>=need:runs.append([start,i-1])
   start=None
 return runs

def evaluate(frames,ref,spec,fps,hard=True,end_ref=None):
 if not frames or fps<=0:raise ValueError('Missing motion frames or fps')
 if any(f.shape!=ref.shape for f in frames):raise ValueError('Frame and canonical geometry differ')
 rm=ref[:,:,3]>0;b=bbox(rm);h=b[3]-b[1];w=b[2]-b[0];foot=int(b[3]-max(12,.12*h));lower=int(b[1]+.65*h);rows=[]
 for i,f in enumerate(frames):
  m=f[:,:,3]>0;bb=bbox(m);rows.append({'frame':i,'seconds':round(i/fps,3),'bbox':bb.astype(int).tolist(),'top_drop_ratio':float((bb[1]-b[1])/h),'height_ratio':float((bb[3]-bb[1])/h),'bottom_shift_ratio':float((bb[3]-b[3])/h),'center_x_shift_ratio':float(((bb[0]+bb[2])-(b[0]+b[2]))/(2*w)),'mask_iou':iou(m,rm),'foot_iou':iou(m[foot:],rm[foot:]),'lower_iou':iou(m[lower:],rm[lower:]),'area_ratio':float(m.sum()/rm.sum())})
 active=standing_idle(spec) and (end_ref is None or np.array_equal(ref,end_ref));checks=[]
 def check(name,predicate,detail,correction):
  runs=sustained(rows,predicate,fps);checks.append({'name':name,'status':'FAIL' if active and hard and runs else 'WARN' if active and runs else 'PASS' if active else 'NOT_APPLICABLE','frame_ranges':runs,'detail':detail,'corrective_generation_instructions':correction if active and runs else ''})
 check('standing_height_collapse',lambda r:r['top_drop_ratio']>=.065 and r['height_ratio']<=.935,'Head-to-ground height drops by at least 6.5% for >=0.25s; geometric evidence of lowering/compression.','Keep the upright standing height and head position stable; animate tiny upper-chest motion only.')
 check('planted_contact_change',lambda r:r['foot_iou']<.55 and r['lower_iou']<.72,'Foot-region silhouette overlap <0.55 and lower-body overlap <0.72 for >=0.25s; strong change in planted region.','Preserve the original lower-body and planted shoe silhouettes throughout the idle.')
 check('stationary_position_drift',lambda r:abs(r['center_x_shift_ratio'])>=.18 and r['mask_iou']<.65 or abs(r['bottom_shift_ratio'])>=.055,'Large sustained horizontal or ground-contact displacement.','Hold the original position, scale and camera framing throughout the idle.')
 steps=[metrics(a,b) for a,b in zip(frames,frames[1:])];last_target=ref if end_ref is None else end_ref
 summary={'min_adjacent_mask_iou':min((x['silhouette_iou'] for x in steps),default=1.),'max_adjacent_rgb_mae':max((x['overlap_rgb_mae'] for x in steps),default=0.),'identical_adjacent_frames':sum(x['different_visible_pixels']==0 for x in steps),'max_top_drop_ratio':max(r['top_drop_ratio'] for r in rows),'min_height_ratio':min(r['height_ratio'] for r in rows),'min_foot_iou':min(r['foot_iou'] for r in rows),'min_lower_iou':min(r['lower_iou'] for r in rows),'min_mask_iou':min(r['mask_iou'] for r in rows),'first_to_canonical':metrics(frames[0],ref),'last_to_canonical':metrics(frames[-1],last_target),'first_to_last':metrics(frames[0],frames[-1])}
 return {'version':VERSION,'scope':'Deterministic geometry only; cannot establish anatomy, identity, naturalness or intended action by itself.','standing_idle_contract':active,'fps':fps,'frame_count':len(frames),'outcome':'FAIL' if any(c['status']=='FAIL' for c in checks) else 'PASS_WITH_DIAGNOSTICS','checks':checks,'summary':summary,'frames':rows}

def inspect(rev,family=None,hard=True):
 rev=Path(rev).resolve();g=read(rev/'generation-manifest.json');spec=read(rev/'source/animation-spec.json');sprite=Path(g['sprite_revision']);m,frames=read_asset(sprite)
 # Canonical conditioning pixels are immutable; no rescaling or registration per frame.
 start=g['starting_image'];p=Path(start['preserved_copy']);
 if sha(p)!=start['source_sha256']:raise IntegrityError('Canonical checksum changed')
 ref=np.array(Image.open(p).convert('RGBA'));end_ref=None
 end=g.get('ending_image')
 if end:
  ep=Path(end['preserved_copy'])
  if sha(ep)!=end['source_sha256']:raise IntegrityError('End canonical checksum changed')
  end_ref=np.array(Image.open(ep).convert('RGBA'))
 fps=m['animation']['fps'];source={'generation_manifest_sha256':sha(rev/'generation-manifest.json'),'sprite_manifest_sha256':sha(sprite/'manifest.json'),'reference_sha256':sha(p)}
 for name,h in m.get('sha256',{}).items():
  if sha(sprite/name)!=h:raise IntegrityError('Source sprite checksum mismatch')
 measured='source_registered_frames'
 if family:
  from finalize_registered_motion import verify
  family=Path(family).resolve();f=verify(family)
  if not family.is_relative_to(rev) or f['source_generation_sha256']!=source['generation_manifest_sha256']:raise IntegrityError('Derivative source mismatch')
  if f['kind']=='canonical_loop':
   measured='verified_family_idle_loop'
   c=f['clips']['idle_loop'];w,h=c['cell_size'];cols=c['columns'];im=Image.open(family/'idle_loop/sheet_rgba.png').convert('RGBA');frames=[np.array(im.crop(((i%cols)*w,(i//cols)*h,(i%cols+1)*w,(i//cols+1)*h))) for i in range(c['frame_count'])];fps=c['fps']
  else:spec={**spec,'action':'other'}
  source['family_manifest_sha256']=sha(family/'family_manifest.json')
 r=evaluate(frames,ref,spec,fps,hard,end_ref=end_ref);r['measured_frames']=measured;r['source']=source;r['revision']=str(rev);r['family']=str(family) if family else None;return r
