"""Linda-inspired isolated limb skinning, exact r002 base and explicit mouth states."""
from pathlib import Path
import math,json
import numpy as np
from PIL import Image,ImageDraw
ROOT=Path.home()/'AIStudio'
REF=ROOT/'outputs/animation-inputs/flat-style-20261206/canonical-references/receptionist-r002/receptionist_front.png'
OUT=ROOT/'outputs/rigs-unified/receptionist/front-layered-r003'
def smooth(lo,hi,x):
 t=max(0.,min(1.,(x-lo)/(hi-lo)));return t*t*(3-2*t)
def main():
 OUT.mkdir(parents=True,exist_ok=False);a=np.array(Image.open(REF).convert('RGBA'));a[a[:,:,3]==0,:3]=0
 y,x=np.indices(a.shape[:2]);visible=a[:,:,3]>0
 def layer(mask):return np.where(mask[:,:,None],a,0).astype(np.uint8)
 headmask=(y<182)&visible
 boundary=np.interp(y,[192,200,220,240,260,275,290,305,315,344],[222,223,221,220,219,226,232,234,235,235])
 right=(x>=boundary)&(y>=192)&(y<=344)&visible
 left=(x<=384-boundary)&(y>=192)&(y<=344)&visible
 # Once sleeve and torso separate in the source silhouette, use the
 # exact outer connected row runs rather than an approximate cut line.
 for yy in range(230,345):
  xs=np.flatnonzero(visible[yy]);runs=np.split(xs,np.where(np.diff(xs)>1)[0]+1)
  if len(runs)>1:
   if len(runs[0]) and runs[0][-1]<173:
    left[yy]=False;left[yy,runs[0]]=True
   if len(runs[-1]) and runs[-1][0]>211:
    right[yy]=False;right[yy,runs[-1]]=True
 body=layer(~(headmask|right|left))
 # The body underlayer is deliberately narrow: only reconstruct the concealed
 # shoulder seam, not the sleeve or any hip/trouser pixels.
 for yy in range(194,240):
  for side,mask in [(1,right),(-1,left)]:
   cut=int(boundary[yy,0] if side==1 else 384-boundary[yy,0])
   sample=cut-side*2
   c=body[yy,sample]
   if c[3]:
    for d in range(0,5):
     xx=cut+side*d
     if mask[yy,xx]:body[yy,xx]=c
 head=layer(headmask)
 # Open mouth is a replacement tile above the original closed mouth;
 # preserve the underlying face and original closed frame exactly.
 patch=a[155:172,181:204].copy()
 skin=tuple(map(int,a[160,192,:3]));dark=tuple(map(int,a[162,192,:3]))
 tile=Image.fromarray(patch);draw=ImageDraw.Draw(tile)
 draw.rectangle((5,6,17,12),fill=(*skin,255))
 draw.polygon([(5,7),(8,5),(14,5),(17,7),(16,11),(13,13),(9,13),(6,11)],fill=(*dark,255))
 openmouth=np.array(tile)
 smile=Image.fromarray(patch);d=ImageDraw.Draw(smile);d.rectangle((5,5,17,12),fill=(*skin,255));d.line([(5,6),(8,9),(13,9),(17,6)],fill=(*dark,255),width=2)
 # Skin-color facial patch, no invented pupils behind the opaque original lenses.
 bones=[{'id':'root','joint':[0,0]},{'id':'chest','parent':'root','joint':[192,274],'allow_translation':True,'angle_limits':[-4,4]},
 {'id':'head','parent':'chest','joint':[0,-92],'angle_limits':[-7,7]},
 {'id':'mouth_open','parent':'head','joint':[0,-19]}, {'id':'mouth_smile','parent':'head','joint':[0,-19]}]
 parts=[];colors=set()
 def save(name,img,bone,pivot,z,weights=None,step=7):
  img=img.copy();img[img[:,:,3]==0,:3]=0;assert np.isin(img[:,:,3],[0,255]).all()
  Image.fromarray(img).save(OUT/(name+'.png'));colors.update(tuple(map(int,c)) for c in np.unique(img[img[:,:,3]>0,:3],axis=0))
  part={'id':name,'bone':bone,'image':name+'.png','pivot':pivot,'z':z}
  if weights:
   ys,xs=np.where(img[:,:,3]>0);xx=np.linspace(max(0,xs.min()-1),min(img.shape[1]-1,xs.max()+1),math.ceil((xs.max()-xs.min()+2)/step)+1);yy=np.linspace(max(0,ys.min()-1),min(img.shape[0]-1,ys.max()+1),math.ceil((ys.max()-ys.min()+2)/step)+1)
   vs=[{'xy':[float(x),float(y)],'weights':{k:float(w) for k,w in weights(x,y).items() if w>1e-10}} for y in yy for x in xx]
   n=len(xx);ts=[]
   for j in range(len(yy)-1):
    for i in range(n-1):
     k=j*n+i;ts.extend([[k,k+1,k+n],[k+1,k+n+1,k+n]])
   part['mesh']={'vertices':vs,'triangles':ts}
  parts.append(part)
 def torso_weights(x,y):
  w=1-smooth(203,273,y);return {'root':1-w,'chest':w}
 save('torso_legs',body,'root',[0,0],0,torso_weights)
 save('head',head,'head',[192,182],3)
 save('open_mouth',openmouth,'mouth_open',[11,8],4)
 save('smile_mouth',np.array(smile),'mouth_smile',[11,8],5)
 for side,mask,sh,el,wr in [('screen_right',right,[228,201],[239,264],[247,315]),('screen_left',left,[156,201],[145,264],[137,315])]:
  upper=side+'_upperarm';fore=side+'_forearm';hand=side+'_hand'
  bones.extend([{'id':upper,'parent':'chest','joint':[sh[0]-192,sh[1]-274],'angle_limits':[-25,25]},{'id':fore,'parent':upper,'joint':[el[0]-sh[0],el[1]-sh[1]],'angle_limits':[-65,65]},{'id':hand,'parent':fore,'joint':[wr[0]-el[0],wr[1]-el[1]],'angle_limits':[-25,25]}])
  def weights(x,y,upper=upper,fore=fore,hand=hand):
   w=smooth(240,286,y);h=smooth(302,329,y);return {upper:1-w,fore:w*(1-h),hand:w*h}
  save(side+'_arm',layer(mask),upper,sh,2,weights,5)
 def dump(n,v):(OUT/n).write_text(json.dumps(v,indent=2)+'\n')
 Image.fromarray(a).save(OUT/'reference.png')
 dump('palette.json',{'colors':sorted(colors)})
 dump('rig.json',{'schema_version':'1.1','character':'receptionist','direction':'front','canvas':[384,576],'anchor':[192,521],'root_origin':[0,0],'palette':'palette.json','references':['reference.png'],'prop_ownership':'character_only','bones':bones,'parts':parts})
 for kind,count,loop in [('talk',42,False)]:
  end=count if loop else count-1;keys=[]
  for f in range(end+1):
   t=f/end;u=math.sin(math.pi*t);s=math.sin(2*math.pi*t);g=(math.sin(math.pi*min(1,max(0,(t-.12)/.75)))**2 if not loop else 0)
   p={b['id']:{} for b in bones}
   p['chest']={'offset':[2.4*s,-6*u if loop else -4*u],'angle':1.2*s}
   p['head']={'angle':3.5*s if loop else -3*u+1.4*math.sin(4*math.pi*t)*u}
   p['screen_right_upperarm']={'angle':-3.5*u-13*g}
   p['screen_right_forearm']={'angle':-4*u-28*g}
   p['screen_right_hand']={'angle':5*g}
   p['screen_left_upperarm']={'angle':3.5*u}
   p['screen_left_forearm']={'angle':3*u}
   p['mouth_open']={'visible':bool(not loop and 4<=f<=36 and f%7 in (1,2,3))}
   p['mouth_smile']={'visible':bool(not loop and 4<=f<=36 and f%7 in (4,5))}
   if f in (0,end):p={b['id']:{} for b in bones};p['mouth_open']={'visible':False};p['mouth_smile']={'visible':False}
   keys.append({'frame':f,'bones':p})
  quality={'display_scale':.61,'min_peak_changed_pixels':1600 if loop else 2200,'protected_regions':[{'id':'hips_and_legs','rect':[155,285,229,576],'max_changed_pixels':0}],'joint_excursions':[{'bone':'head','min_display_px':3},{'bone':'screen_right_hand','min_display_px':5 if loop else 20}]}
  quality['max_detached_pixels']=0
  if not loop:quality['visibility_tracks']=[{'bone':'mouth_open','min_visible_frames':8,'min_hidden_frames':8}]
  clip={'schema_version':'1.1','id':'receptionist_reception_standing_'+kind,'revision':'layered_r004','rig':'rig.json','action':'idle' if loop else 'object_interaction','fps':12,'frame_count':count,'columns':8,'loop':loop,'keyframes':keys,'previous_endpoint':'reference.png','motion_quality':quality}
  if not loop:clip['expected_endpoint']='reference.png'
  dump(kind+'.json',clip)
if __name__=='__main__':main()
