import json,shutil,numpy as np
from pathlib import Path
from PIL import Image
B=Path.home()/'AIStudio/outputs/rigs-unified'
for ch,view,rev in [('scientistfemale','front',3),('waiter','front',1),('waiter','back',1),('waiter','left',2),('waiter','right',1)]:
 s=B/ch/f'standard-{view}-r{rev:03}';d=s.with_name(s.name+'-review_r010');shutil.copytree(s,d);r=json.loads((d/'rig.json').read_text());a=np.array(Image.open(d/'reference.png'));body=np.array(Image.open(d/'torso.png'));y,x=np.indices(a.shape[:2]);
 for part in r['parts']:
  if not part['id'].endswith('_arm'):continue
  p=d/part['image'];arm=np.array(Image.open(p));vis=arm[:,:,3]>0
  # Below the sleeve cuff, retain only skin colors sampled from the actual hand.
  if ch=='scientistfemale':sx=137 if part['id'].startswith('left') else 247;sy=333;cut=320
  elif view in ('front','back'):sx=136 if part['id'].startswith('left') else 245;sy=312;cut=255
  else:sx=202 if view=='left' else 182;sy=319;cut=255
  sample=a[sy-5:sy+5,sx-5:sx+5];colors=np.unique(sample[sample[:,:,3]>0,:3],axis=0);skin=np.zeros(vis.shape,bool)
  for color in colors:skin|=np.all(a[:,:,:3]==color,axis=2)
  # also include warm skin shades from antialias-free source palette
  rgb=a[:,:,:3].astype(int);skin|=(rgb[:,:,0]>145)&(rgb[:,:,0]>rgb[:,:,1]+12)&(rgb[:,:,1]>rgb[:,:,2]+8)
  remove=vis&(y>=cut)&~skin;body[remove]=a[remove];arm[remove]=0;Image.fromarray(arm).save(p)
  # Remove stationary underlayer copies of skin; keep garment pixels stationary.
  overlap=(arm[:,:,3]>0)&(y>=cut)&skin;body[overlap]=0
 Image.fromarray(body).save(d/'torso.png');p=d/'clip.json';c=json.loads(p.read_text());c['revision']='review_r010';p.write_text(json.dumps(c,indent=2)+'\n');print(p,flush=True)
