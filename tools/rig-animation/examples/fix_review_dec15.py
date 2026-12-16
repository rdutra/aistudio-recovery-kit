import json,math,shutil
from pathlib import Path
import numpy as np
from PIL import Image
B=Path.home()/'AIStudio/outputs/rigs-unified'
def clone(rel,rev):
 s=B/rel;d=s.with_name(s.name+'-'+rev);shutil.copytree(s,d);p=d/'clip.json';c=json.loads(p.read_text());c['revision']=rev;r=json.loads((d/'rig.json').read_text());return d,p,c,r
def save(d,p,c,r):
 p.write_text(json.dumps(c,indent=2)+'\n');(d/'rig.json').write_text(json.dumps(r,indent=2)+'\n');print(p,flush=True)
for ch in ['father','coworker']:
 d,p,c,r=clone(ch+'/continuous-legacy-r008/front/clipdir','review_r009')
 for k in c['keyframes']:
  u=math.sin(2*math.pi*k['frame']/c['frame_count']);
  for side,s in [('screen_left',-1),('screen_right',1)]:
   k['bones'][side+'_upperarm']['angle']=s*2*u;k['bones'][side+'_forearm']['angle']=s*5*u
 c['keyframes'][-1]['bones']=c['keyframes'][0]['bones'];save(d,p,c,r)
d,p,c,r=clone('father/continuous-legacy-r008/left/clipdir','review_r009')
for k in c['keyframes']:
 f=k['frame']%16
 for side,start in [('far',0),('near',8)]:
  t=f-start
  if 0<t<8:k['bones'][side+'_foot']['angle']+=12*math.sin(math.pi*t/8)
c['keyframes'][-1]['bones']=c['keyframes'][0]['bones'];save(d,p,c,r)
# Pin the shoulder cap to the torso with a smooth transition into the moving upper arm.
for view,rel in [('right','coworker/continuous-walk-r006/right'),('left','coworker/continuous-walk-r005/left')]:
 d,p,c,r=clone(rel,'review_r009')
 for part in r['parts']:
  if not part['id'].endswith('_arm'):continue
  for v in part['mesh']['vertices']:
   t=max(0,min(1,(v['xy'][1]-part['pivot'][1]+8)/34));t=t*t*(3-2*t);v['weights']={k:w*t for k,w in v['weights'].items() if w*t>1e-12};v['weights']['torso']=1-t
 save(d,p,c,r)
