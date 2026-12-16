"""Owner review corrections; immutable candidates, no game asset writes."""
import json, math, shutil, urllib.request, subprocess, sys
from pathlib import Path
import numpy as np
from PIL import Image
ROOT=Path.home()/'AIStudio'; B=ROOT/'outputs/rigs-unified'; OUT=B/'review-20261216'; OUT.mkdir(exist_ok=True)
PY=sys.executable; renderer=ROOT/'tools/rig-animation/render_rig_animation.py'
def smooth(a,b,x):
 t=max(0.,min(1.,(x-a)/(b-a)));return t*t*(3-2*t)
def weights(w):
 w={k:float(v) for k,v in w.items() if v>1e-10};s=sum(w.values());return {k:v/s for k,v in w.items()}
def clone(rel,name,clip='clip.json'):
 src=B/rel;dst=OUT/name
 if not dst.exists():shutil.copytree(src,dst)
 return dst,json.loads((src/clip).read_text()),json.loads((src/'rig.json').read_text())
def mesh(img,fn,step=5):
 a=np.asarray(Image.open(img).convert('RGBA')); yy,xx=np.where(a[:,:,3]>0);x0=max(0,xx.min()-1);x1=min(a.shape[1]-1,xx.max()+1);y0=max(0,yy.min()-1);y1=min(a.shape[0]-1,yy.max()+1)
 xs=np.linspace(x0,x1,math.ceil((x1-x0)/step)+1);ys=np.linspace(y0,y1,math.ceil((y1-y0)/step)+1);n=len(xs);vs=[{'xy':[float(x),float(y)],'weights':weights(fn(x,y))} for y in ys for x in xs];ts=[]
 for j in range(len(ys)-1):
  for i in range(n-1):k=j*n+i;ts.extend([[k,k+1,k+n],[k+1,k+n+1,k+n]])
 return {'vertices':vs,'triangles':ts}
def pin(part,body):
 for v in part['mesh']['vertices']:
  t=smooth(-8,30,v['xy'][1]-part['pivot'][1]);w={k:t*z for k,z in v['weights'].items()};w[body]=w.get(body,0)+1-t;v['weights']=weights(w)
def save(dst,c,r,j):
 c['revision']='review_20261216_r011';c['rig']='rig.json'
 if c['loop']:c['keyframes'][-1]['bones']=c['keyframes'][0]['bones']
 for n,obj in [('rig.json',r),('clip.json',c)]: (dst/n).write_text(json.dumps(obj,indent=2)+'\n')
 p=dst/'clip.json';run=subprocess.run([PY,str(renderer),str(p),'--dry-run'],capture_output=True,text=True)
 if run.returncode: print('PREFLIGHT FAILED',dst.name,run.stdout,run.stderr,flush=True);return
 try:
  req=urllib.request.Request('http://127.0.0.1:8420/api/queue/'+j+'/correction',data=json.dumps({'clip_path':str(p)}).encode(),headers={'Content-Type':'application/json','X-AIStudio':'1'},method='POST');result=json.load(urllib.request.urlopen(req));print('SUBMITTED',dst.name,result['id'],result['status'],flush=True)
 except urllib.error.HTTPError as e:print('SUBMIT FAILED',dst.name,e.code,e.read().decode(),flush=True)
for view,rel,j in [('right','coworker/continuous-walk-r006/right-review_r009','5e879f7c99a24ce98654f66f5e753e3b'),('left','coworker/continuous-walk-r005/left-review_r009','231e3d8362f54fdd9b30d3e9658b154c')]:
 d,c,r=clone(rel,'coworker_walk_'+view)
 for p in r['parts']:
  if 'mesh' in p:
   for v in p['mesh']['vertices']:v['weights']=weights(v['weights'])
 save(d,c,r,j)
# Front idle: remove torso sway that opened a joint; smoothly blend neck and shoulder caps.
d,c,r=clone('father/continuous-legacy-r008/front/clipdir','father_idle_front');r['bones'].append({'id':'head','parent':'torso','joint':[0,-153],'angle_limits':[-8,8]})
for p in r['parts']:
 if p['id'].endswith('_arm'):pin(p,'torso')
 if p['id']=='torso_head':p['mesh']=mesh(d/p['image'],lambda x,y:{'head':1-smooth(85,125,y),'torso':smooth(85,125,y)})
for k in c['keyframes']:
 u=math.sin(2*math.pi*k['frame']/c['frame_count']);z=k['bones'];z['torso']={};z['head']={'angle':2.5*u}
 for side,s in [('screen_left',-1),('screen_right',1)]:z[side+'_upperarm']={'angle':s*.8*u};z[side+'_forearm']={'angle':s*3*u}
save(d,c,r,'080f443c35384f8fad0277d685e3ca5a')
# Re-author the four low-amplitude performances with smooth held/rest endpoints.
for name,j,file in [('coworker_seated_listen','5edcbfdc6d5147e9b0f55c381dbdd286','idle_r002.json'),('coworker_walk_front','839928dbc85f4a78b0e0907ff3995cb1','clip.json'),('scientistfemale_standing_idle_front','69728054ff2141cbb2b6fb8b6c93c556','idle_r002.json'),('father_standing_smile','a6b665e9d7154f0faecec5305cf96b51','clip.json')]:
 d,c,r=clone('queue-migration-20261215/'+name,name,file)
 if name=='father_standing_smile':
  r['bones'].insert(1,{'id':'head','parent':'root','joint':[192,161],'angle_limits':[-8,8]});r['bones'][2]['parent']='head';r['bones'][2]['joint']=[25,-21]
  for p in r['parts']:
   for v in p['mesh']['vertices']:
    x,y=v['xy'];e=v['weights'].get('expression',0);h=(1-e)*(1-smooth(145,185,y));v['weights']=weights({'expression':e,'head':h,'root':1-e-h})
 for k in c['keyframes']:
  f=k['frame'];n=c['frame_count'] if c['loop'] else c['frame_count']-1;u=math.sin(math.pi*f/n)**2;s=math.sin(2*math.pi*f/n);z=k['bones']
  if name=='coworker_seated_listen':z['head']={'offset':[0,-4*u],'angle':3.5*u}
  elif name=='scientistfemale_standing_idle_front':z['breath']={'offset':[0,-5*u],'angle':1.6*s}
  elif name=='coworker_walk_front':
   z['foot_left']={'offset':[0,-16*max(0,s)]};z['foot_right']={'offset':[0,-16*max(0,-s)]};z['arm_left']={'offset':[0,6*s]};z['arm_right']={'offset':[0,-6*s]}
  else:z['expression']={'offset':[0,-5*u]};z['head']={'angle':2.8*u}
 c['motion_quality']={'display_scale':.61,'max_detached_pixels':0}
 save(d,c,r,j)
# Serve uses exactly the same reference and repaired clothing segmentation as the left idle.
d,c,r=clone('waiter/standard-left-r002-review_r010','waiter_restaurant_serve');c['id']='waiter_restaurant_serve';c['action']='object_interaction';c['loop']=False;c['frame_count']=24;c['expected_endpoint']='reference.png';c['keyframes']=[]
for p in r['parts']:
 if p['id']=='near_arm':pin(p,'root')
for f in range(24):
 u=math.sin(math.pi*f/23)**2;z={b['id']:{} for b in r['bones']};z['near_upperarm']={'angle':14*u};z['near_forearm']={'angle':32*u};z['near_hand']={'angle':-8*u};z['head']={'angle':-1.2*u};c['keyframes'].append({'frame':f,'bones':z})
save(d,c,r,'c74db16db80948c8bdadab6dc6b9d8ea')
