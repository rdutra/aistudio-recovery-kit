"""Shared receptionist r002 front rig, with independent idle and talk clips."""
from pathlib import Path
import math,json
import numpy as np
from PIL import Image
ROOT=Path.home()/'AIStudio'
REF=ROOT/'outputs/animation-inputs/flat-style-20261206/canonical-references/receptionist-r002/receptionist_front.png'
OUT=ROOT/'outputs/rigs-unified/receptionist/front-r001'
def smooth(lo,hi,x):
 t=max(0.,min(1.,(x-lo)/(hi-lo)));return t*t*(3-2*t)
def main():
 OUT.mkdir(parents=True,exist_ok=False)
 a=np.array(Image.open(REF).convert('RGBA'));a[a[:,:,3]==0,:3]=0
 assert a.shape==(576,384,4) and np.isin(a[:,:,3],[0,255]).all()
 Image.fromarray(a).save(OUT/'reference.png');Image.fromarray(a).save(OUT/'body.png')
 def dump(n,v):(OUT/n).write_text(json.dumps(v,indent=2)+'\n')
 dump('palette.json',{'colors':np.unique(a[a[:,:,3]>0,:3],axis=0).tolist()})
 bones=[{'id':'root','joint':[0,0]},{'id':'breath','parent':'root','joint':[192,285],'allow_translation':True},{'id':'mouth','parent':'breath','joint':[0,-122],'allow_translation':True},{'id':'upperarm','parent':'root','joint':[232,199],'angle_limits':[-25,25]},{'id':'forearm','parent':'upperarm','joint':[10,74],'angle_limits':[-35,35]}]
 ys,xs=np.where(a[:,:,3]>0);xx=np.linspace(xs.min()-1,xs.max()+1,math.ceil((xs.max()-xs.min()+2)/5)+1);yy=np.linspace(ys.min()-1,ys.max()+1,math.ceil((ys.max()-ys.min()+2)/6)+1)
 vertices=[]
 for y in yy:
  for x in xx:
   breath=1-smooth(195,278,y)
   arm=smooth(214,238,x)*smooth(185,214,y)*(1-smooth(344,360,y))
   breath*=1-arm
   mouth=max(0,1-abs(x-192)/12)*max(0,1-abs(y-163)/10)*breath
   w=smooth(248,292,y)
   weights={'root':1-breath-arm,'breath':breath-mouth,'mouth':mouth,'upperarm':arm*(1-w),'forearm':arm*w}
   weights={k:float(v) for k,v in weights.items() if v>1e-9}
   assert len(weights)<=4
   vertices.append({'xy':[float(x),float(y)],'weights':weights})
 n=len(xx);tri=[]
 for j in range(len(yy)-1):
  for i in range(n-1):
   k=j*n+i;tri.extend([[k,k+1,k+n],[k+1,k+n+1,k+n]])
 dump('rig.json',{'schema_version':'1.1','character':'receptionist','direction':'front','canvas':[384,576],'anchor':[192,521],'root_origin':[0,0],'palette':'palette.json','references':['reference.png'],'prop_ownership':'character_only','bones':bones,'parts':[{'id':'body','bone':'root','image':'body.png','pivot':[0,0],'z':0,'mesh':{'vertices':vertices,'triangles':tri}}]})
 for kind,count,loop in [('idle',24,True),('talk',36,False)]:
  end=count if loop else count-1;keys=[]
  for f in range(end+1):
   u=math.sin(math.pi*f/end);gesture=u*u if not loop else 0
   p={'root':{},'breath':{'offset':[0,-4*u if loop else -2*u]},'mouth':{'offset':[0,0 if loop else 2*gesture*math.sin(2*math.pi*f/6)]},'upperarm':{'angle':-13*gesture},'forearm':{'angle':-21*gesture}}
   if f in (0,end):p={b['id']:{} for b in bones}
   keys.append({'frame':f,'bones':p})
  clip={'schema_version':'1.1','id':'receptionist_reception_standing_'+kind,'revision':'rig_r001','rig':'rig.json','action':'idle' if loop else 'object_interaction','fps':12,'frame_count':count,'columns':8,'loop':loop,'keyframes':keys,'previous_endpoint':'reference.png'}
  if not loop:clip['expected_endpoint']='reference.png'
  dump(kind+'.json',clip)
if __name__=='__main__':main()
