"""First migration batch: canonical-source weighted motion, no production writes."""
from pathlib import Path
import json,math,sys
import numpy as np
from PIL import Image
ROOT=Path.home()/'AIStudio';R=ROOT/'outputs/animation-inputs/flat-style-20261206';OUT=ROOT/'outputs/rigs-unified/queue-migration-20261215'
def smooth(lo,hi,x):
 t=max(0.,min(1.,(x-lo)/(hi-lo)));return t*t*(3-2*t)
def mesh(a,weight,step=8):
 ys,xs=np.where(a[:,:,3]>0);x0,x1=max(0,xs.min()-1),min(a.shape[1]-1,xs.max()+1);y0,y1=max(0,ys.min()-1),min(a.shape[0]-1,ys.max()+1)
 xx=np.linspace(x0,x1,math.ceil((x1-x0)/step)+1);yy=np.linspace(y0,y1,math.ceil((y1-y0)/step)+1)
 vs=[{'xy':[float(x),float(y)],'weights':{k:float(w) for k,w in weight(x,y).items() if w>1e-12}} for y in yy for x in xx]
 n=len(xx);ts=[]
 for j in range(len(yy)-1):
  for i in range(n-1):
   k=j*n+i;ts.extend([[k,k+1,k+n],[k+1,k+n+1,k+n]])
 return {'vertices':vs,'triangles':ts}
def build(jid,ch,view,ref,action,bones,weights,pose,count=24,loop=True,parts=None,contacts=None):
 d=OUT/jid;d.mkdir(parents=True,exist_ok=False);a=np.array(Image.open(ref).convert('RGBA'));a[a[:,:,3]==0,:3]=0
 assert np.isin(a[:,:,3],[0,255]).all()
 Image.fromarray(a).save(d/'reference.png')
 if parts is None:parts=[('body',a,'root',[0,0],0,weights)]
 colors=set();ps=[]
 for name,img,bone,pivot,z,ws in parts:
  img=img.copy();img[img[:,:,3]==0,:3]=0;Image.fromarray(img).save(d/(name+'.png'))
  colors.update(tuple(map(int,c)) for c in np.unique(img[img[:,:,3]>0,:3],axis=0))
  p={'id':name,'bone':bone,'image':name+'.png','pivot':pivot,'z':z}
  if ws:p['mesh']=mesh(img,ws,6 if jid=='father_standing_smile' else 8)
  ps.append(p)
 def dump(n,v):(d/n).write_text(json.dumps(v,indent=2)+'\n')
 dump('palette.json',{'colors':sorted(colors)})
 dump('rig.json',{'schema_version':'1.1','character':ch,'direction':view,'canvas':[384,576],'anchor':[192,521],'root_origin':[0,0],'palette':'palette.json','references':['reference.png'],'prop_ownership':'character_only','bones':[{'id':'root','joint':[0,0]}]+bones,'parts':ps})
 end=count if loop else count-1;keys=[]
 for f in range(end+1):
  values=pose(f,end);keys.append({'frame':f,'bones':{b['id']:values.get(b['id'],{}) for b in [{'id':'root'}]+bones}})
 if loop:keys[-1]['bones']=keys[0]['bones']
 c={'schema_version':'1.1','id':jid,'revision':'rig_r001','rig':'rig.json','action':action,'fps':12,'frame_count':count,'columns':8,'loop':loop,'keyframes':keys,'previous_endpoint':'reference.png'}
 if not loop:c['expected_endpoint']='reference.png'
 if contacts:c['contacts']=contacts
 dump('clip.json',c);print(d/'clip.json',flush=True)
def bone(id,x,y):return {'id':id,'parent':'root','joint':[x,y],'allow_translation':True}
def mix(k,w):return {'root':1-w,k:w}
def wave(f,n):return math.sin(math.pi*f/n)**2
# Seated reference: keep hands, legs and seat planted; only neck/head shifts gently.
build('coworker_seated_listen','coworker','right',R/'anthropos-production-20261206/manual-endpoints-v001/coworker_seated_turned_canonical_r003.png','idle',[bone('head',86,211)],lambda x,y:mix('head',1-smooth(208,242,y)),lambda f,n:{'head':{'offset':[0,-2*wave(f,n)],'angle':.7*wave(f,n)}})
# Scientist: stationary feet and lower body; breath in shoulders and head.
build('scientistfemale_standing_idle_front','scientistfemale','front',R/'canonical-references/scientistfemale-r001/scientistfemale_front.png','idle',[bone('breath',192,290)],lambda x,y:mix('breath',1-smooth(225,300,y)),lambda f,n:{'breath':{'offset':[0,-2*wave(f,n)]}})
# Front gait: projected depth movement, preserve leg anatomy and alternate planted feet.
def gait_weights(x,y):
 side='left' if x<192 else 'right'
 w=smooth(334,475,y)
 arm=(1-smooth(135,153,x) if x<192 else smooth(229,250,x))*smooth(200,270,y)*(1-smooth(320,354,y))
 return {'root':1-w-arm,'foot_'+side:w,'arm_'+side:arm}
def gait(f,n):
 s=math.sin(2*math.pi*f/n)
 return {'foot_left':{'offset':[0,-9*max(0,s)]},'foot_right':{'offset':[0,-9*max(0,-s)]},'arm_left':{'offset':[0,3*s]},'arm_right':{'offset':[0,-3*s]}}
# Both feet at rest at frames 0 and 12. Each planted track covers its half.
contacts=[{'bone':'foot_right','point':[0,0],'start':0,'end':12,'ground_y':520,'tolerance_px':.001,'x_per_frame':0},{'bone':'foot_left','point':[0,0],'start':12,'end':23,'ground_y':520,'tolerance_px':.001,'x_per_frame':0}]
build('coworker_walk_front','coworker','front',R/'references-despilled/coworker_front.png','walking',[bone('foot_left',160,520),bone('foot_right',220,520),bone('arm_left',125,325),bone('arm_right',260,325)],gait_weights,gait,contacts=contacts)
# Father: localized cheek/mouth raise with stationary feet and head.
def face(x,y):return max(0,1-abs(x-217)/17)*max(0,1-abs(y-140)/16)
build('father_standing_smile','father','right',R/'references-despilled/father_right.png','object_interaction',[bone('expression',217,140)],lambda x,y:mix('expression',face(x,y)),lambda f,n:{'expression':{'offset':[0,-2.5*wave(f,n)]}},loop=False)
# Waiter: arm on near side, segment along outer sleeve and skin. Use exact reference at rest.
p=R/'canonical-references/waiter-r002/waiter_left.png';a=np.array(Image.open(p).convert('RGBA'));y,x=np.indices(a.shape[:2])
# inspect silhouette: near sleeve/arm is x>=199 at y>=170, its cuff and hand extend left.
boundary=np.interp(y,[158,177,203,235,260,300,335],[207,200,201,201,199,189,188])
mask=(x>=boundary)&(y>=158)&(y<=335)&(a[:,:,3]>0)
arm=np.where(mask[:,:,None],a,0).astype(np.uint8);body=a.copy();body[mask]=0
# rebuild a small concealed apron edge from the adjacent visible body color.
for yy in range(175,318):
 valid=np.where((body[yy,:,3]>0)&(np.arange(384)<boundary[yy,0]))[0]
 if len(valid):
  c=body[yy,valid[-1]]
  for xx in range(int(boundary[yy,0]),min(int(boundary[yy,0])+7,238)):
   if mask[yy,xx]:body[yy,xx]=c
sh=[211,177];el=[215,248];wr=[202,311]
b=[{'id':'shoulder','parent':'root','joint':sh},{'id':'elbow','parent':'shoulder','joint':[el[0]-sh[0],el[1]-sh[1]]},{'id':'wrist','parent':'elbow','joint':[wr[0]-el[0],wr[1]-el[1]]}]
def arm_weights(x,y):
 w=smooth(218,278,y);h=smooth(296,325,y);return {'shoulder':1-w,'elbow':w*(1-h),'wrist':w*h}
def reach(f,n):
 u=wave(f,n);return {'shoulder':{'angle':22*u},'elbow':{'angle':42*u},'wrist':{'angle':-12*u}}
build('waiter_restaurant_serve','waiter','left',p,'object_interaction',b,None,reach,loop=False,parts=[('body',body,'root',[0,0],0,None),('arm',arm,'shoulder',sh,1,arm_weights)])
