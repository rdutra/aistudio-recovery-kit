from pathlib import Path
import json,math
import numpy as np
from PIL import Image
ROOT=Path.home()/'AIStudio'; BASE=ROOT/'outputs/rigs-unified'; REF=ROOT/'outputs/animation-inputs/flat-style-20261206/canonical-references'
def smooth(a,b,x):
 t=max(0,min(1,(x-a)/(b-a)));return t*t*(3-2*t)
def build(ch,view,ref,chains,head,action):
 out=BASE/ch/('standard-'+view+'-r001');out.mkdir(parents=True,exist_ok=False)
 a=np.array(Image.open(ref).convert('RGBA'));a[a[:,:,3]==0,:3]=0;y,x=np.indices(a.shape[:2]);vis=a[:,:,3]>0;body=a.copy();parts=[];bones=[{'id':'root','joint':[0,0]},{'id':'head','parent':'root','joint':head,'angle_limits':[-15,15]}]
 def save(name,img,bone,pivot,z,weights=None):
  img=img.copy();img[img[:,:,3]==0,:3]=0;Image.fromarray(img).save(out/(name+'.png'));p={'id':name,'image':name+'.png','bone':bone,'pivot':pivot,'z':z}
  if weights:
   yy,xx=np.where(img[:,:,3]>0);xs=np.linspace(max(0,xx.min()-1),min(383,xx.max()+1),math.ceil((xx.max()-xx.min()+2)/5)+1);ys=np.linspace(max(0,yy.min()-1),min(575,yy.max()+1),math.ceil((yy.max()-yy.min()+2)/5)+1);n=len(xs);v=[{'xy':[float(i),float(j)],'weights':weights(i,j)} for j in ys for i in xs];t=[]
   for j in range(len(ys)-1):
    for i in range(n-1):k=j*n+i;t.extend([[k,k+1,k+n],[k+1,k+n+1,k+n]])
   p['mesh']={'vertices':v,'triangles':t}
  parts.append(p)
 for name,ids,joints,mask,z in chains(x,y,vis):
  mask=mask&vis;img=np.where(mask[:,:,None],a,0);body[mask]=0
  for i,(id,j) in enumerate(zip(ids,joints)):
   parent='root' if i==0 else ids[i-1];prev=[0,0] if i==0 else joints[i-1];bones.append({'id':id,'parent':parent,'joint':[j[0]-prev[0],j[1]-prev[1]],'angle_limits':[-35,35] if i==0 else [-70,70]})
  def weights(x,y):
   w=smooth(joints[1][1]-32,joints[1][1]+32,y);h=smooth(joints[2][1]-22,joints[2][1]+12,y);return {k:float(v) for k,v in zip(ids,[1-w,w*(1-h),w*h]) if v>1e-12}
  save(name,img,ids[0],joints[0],z,weights)
 hm=(y<head[1])&vis;save('head',np.where(hm[:,:,None],a,0),'head',head,4);body[hm]=0;save('torso',body,'root',[0,0],0)
 def dump(n,d):(out/n).write_text(json.dumps(d,indent=2)+'\n')
 Image.fromarray(a).save(out/'reference.png');dump('palette.json',{'colors':np.unique(a[vis,:3],axis=0).tolist()});dump('rig.json',{'schema_version':'1.1','character':ch,'direction':view,'canvas':[384,576],'anchor':[192,521],'root_origin':[0,0],'palette':'palette.json','references':['reference.png'],'prop_ownership':'character_only','bones':bones,'parts':parts})
 keys=[]
 for f in range(25):
  u=math.sin(math.pi*f/24)**2;p={b['id']:{} for b in bones};p['head']={'angle':1.5*u}
  for b in bones:
   if b['id'].endswith('forearm'):p[b['id']]={'angle':(3 if 'left' in b['id'] else -3)*u}
  keys.append({'frame':f,'bones':p})
 keys[-1]['bones']=keys[0]['bones'];dump('clip.json',{'schema_version':'1.1','id':ch+'_articulated_idle_'+view,'revision':'standard_r001','rig':'rig.json','action':'idle','fps':12,'frame_count':24,'columns':8,'loop':True,'keyframes':keys,'previous_endpoint':'reference.png','motion_quality':{'max_detached_pixels':0,'display_scale':.61}});print(out/'clip.json')
def scientist(x,y,v):
 for side,sgn in [('left',-1),('right',1)]:
  boundary=np.interp(y,[190,210,250,280,320,350],[31,32,35,40,44,44]);m=((x-192)*sgn>=boundary)&(y>=190)&(y<=350)
  yield side+'_arm',[side+'_upperarm',side+'_forearm',side+'_hand'],[[192+sgn*35,207],[192+sgn*43,268],[192+sgn*54,323]],m,2
  m=((x-192)*sgn>0)&(y>=386);yield side+'_leg',[side+'_thigh',side+'_shin',side+'_foot'],[[192+sgn*21,365],[192+sgn*22,438],[192+sgn*24,502]],m,1
def waiter(x,y,v):
 boundary=np.interp(y,[158,177,203,235,260,300,335],[207,200,201,201,199,189,188]);m=(x>=boundary)&(y>=158)&(y<=335);yield 'near_arm',['near_upperarm','near_forearm','near_hand'],[[211,177],[215,248],[202,311]],m,2
 yield 'near_leg',['near_thigh','near_shin','near_foot'],[[202,355],[207,435],[207,501]],y>=376,1
build('scientistfemale','front',REF/'scientistfemale-r001/scientistfemale_front.png',scientist,[192,187],'idle');build('waiter','left',REF/'waiter-r002/waiter_left.png',waiter,[199,143],'idle')
