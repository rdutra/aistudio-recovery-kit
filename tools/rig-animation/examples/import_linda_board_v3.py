"""Author a non-production, editable rear-view board gesture from r005 art."""
import sys,math,json,hashlib
from pathlib import Path
import numpy as np
from PIL import Image
def main():
    root=Path.home()/'AIStudio'
    ref=root/'outputs/animation-inputs/flat-style-20261206/canonical-references/linda-r005/linda_back.png'
    dest=Path(sys.argv[1]).resolve();dest.mkdir(parents=True,exist_ok=False)
    original=np.array(Image.open(ref).convert('RGBA'));a=np.pad(original[:,1:][:,::-1],((0,0),(1,0),(0,0)))
    y,x=np.indices(a.shape[:2]);rgb=a[:,:,:3]
    # Reflect the original rear silhouette, since the original bag is on the
    # same screen side as the front. The free arm is now on screen-left.
    boundary=384-np.interp(y,[194,207,230,273,293,325,358],[224,222,225,230,234,234,234])
    mask=(x<=boundary)&(y>=194)&(y<=358)&(a[:,:,3]>0)
    arm=np.where(mask[:,:,None],a,0).astype(np.uint8)
    body=a.copy();body[mask]=0
    # Restore only concealed jacket pixels beneath the inner shoulder seam.
    for yy in range(194,326):
        edge=384-int(np.interp(yy,[194,212,260,290,325],[225,232,233,234,235]))
        for xx in range(edge,int(boundary[yy,0])+1):
            if mask[yy,xx]:
                body[yy,xx]=[89,93,28,255]
    # Partition the head without altering its visible rest silhouette.
    headmask=(y<181)&(a[:,:,3]>0)
    head=np.where(headmask[:,:,None],body,0).astype(np.uint8);body[headmask]=0
    sh=np.array([152.,207.]);el=np.array([140.,282.]);wr=np.array([137.,335.])
    origin=np.array([192.,324.]);neck=np.array([192.,180.])
    bones=[{'id':'root','joint':[0,0]},
           {'id':'head','parent':'root','joint':(neck-origin).tolist(),'angle_limits':[-5,5]},
           {'id':'upperarm','parent':'root','joint':(sh-origin).tolist(),'angle_limits':[-10,85]},
           {'id':'forearm','parent':'upperarm','joint':(el-sh).tolist(),'angle_limits':[-10,105]},
           {'id':'hand','parent':'forearm','joint':(wr-el).tolist(),'angle_limits':[-20,20]}]
    colors=set();parts=[]
    def save_part(name,img,bone,pivot,z,mesh=False):
        img=img.copy();img[img[:,:,3]==0,:3]=0
        assert np.isin(img[:,:,3],[0,255]).all()
        Image.fromarray(img).save(dest/(name+'.png'))
        colors.update(tuple(map(int,c)) for c in np.unique(img[img[:,:,3]>0,:3],axis=0))
        p={'id':name,'bone':bone,'pivot':pivot.tolist(),'z':z,'image':name+'.png'}
        if mesh:
            ys,xs=np.where(img[:,:,3]>0);xx=np.linspace(xs.min()-1,xs.max()+1,math.ceil((xs.max()-xs.min()+2)/4)+1);yy=np.linspace(ys.min()-1,ys.max()+1,math.ceil((ys.max()-ys.min()+2)/4)+1)
            def smooth(lo,hi,v):
                t=max(0,min(1,(v-lo)/(hi-lo)));return t*t*(3-2*t)
            vs=[]
            for y in yy:
                for x in xx:
                    w1=smooth(el[1]-35,el[1]+35,y);w2=smooth(wr[1]-14,wr[1]+14,y)
                    ws={k:float(w) for k,w in zip(('upperarm','forearm','hand'),(1-w1,w1*(1-w2),w1*w2)) if w>0}
                    vs.append({'xy':[float(x),float(y)],'weights':ws})
            n=len(xx);ts=[]
            for j in range(len(yy)-1):
                for i in range(n-1):
                    k=j*n+i;ts.extend([[k,k+1,k+n],[k+1,k+n+1,k+n]])
            p['mesh']={'vertices':vs,'triangles':ts}
        parts.append(p)
    save_part('body_and_bag',body,'root',origin,0)
    save_part('head',head,'head',neck,1)
    save_part('reaching_arm',arm,'upperarm',sh,2,True)
    Image.fromarray(a).save(dest/'reference_corrected_back.png')
    Image.fromarray(original).save(dest/'reference_original_back.png')
    def dump(name,obj):(dest/name).write_text(json.dumps(obj,indent=2)+'\n')
    dump('palette.json',{'colors':sorted(colors)})
    dump('rig.json',{'schema_version':'1.1','character':'linda','direction':'back','canvas':[384,576],'anchor':[192,521],'root_origin':origin.tolist(),'palette':'palette.json','references':['reference_corrected_back.png','reference_original_back.png'],'prop_ownership':'bag remains rigid on screen-right; board independent','bones':bones,'parts':parts})
    # Analytic two-link IK: target wrist follows an eased arc derived from a
    # comfortable bent pose; choose the elbow branch continuous with rest.
    def rot(t):
        c,s=math.cos(t),math.sin(t);return np.array([[c,-s],[s,c]])
    l1=np.linalg.norm(el-sh);l2=np.linalg.norm(wr-el)
    def pose(u):
        # Derive the wrist path from increasing joint flexion, then solve
        # its actual target using fixed limb lengths, without translation.
        a1=math.radians(75*u);a2=math.radians(84*u)
        goal=sh+rot(a1)@(el-sh)+rot(a1+a2)@(wr-el)
        v=goal-sh;d=np.linalg.norm(v);unit=v/d
        along=(l1*l1-l2*l2+d*d)/(2*d)
        height=math.sqrt(max(0,l1*l1-along*along))
        perp=np.array([-unit[1],unit[0]])
        candidates=[sh+along*unit+sign*height*perp for sign in (-1,1)]
        desired=sh+rot(a1)@(el-sh)
        k=min(candidates,key=lambda p:np.linalg.norm(p-desired))
        ang=lambda v:math.atan2(v[1],v[0])
        wrap=lambda t:(math.degrees(t)+180)%360-180
        upper=wrap(ang(k-sh)-ang(el-sh));lower=wrap(ang(goal-k)-ang(wr-el)-math.radians(upper))
        return {'root':{},'head':{'angle':-2*u},'upperarm':{'angle':upper},'forearm':{'angle':lower},'hand':{'angle':-7*u}}
    keys=[]
    for f in range(24):
        t=max(0,min(1,(f-2)/9)) if f<=14 else max(0,min(1,(23-f)/9))
        u=t*t*(3-2*t)
        keys.append({'frame':f,'bones':pose(u)})
    # Force exact rest pose at both ends.
    keys[0]['bones']=keys[-1]['bones']={b['id']:{} for b in bones}
    dump('clip.json',{'schema_version':'1.1','id':'board_inspect_back_v3','revision':'r003','rig':'rig.json','action':'gesture','fps':12,'frame_count':24,'columns':8,'loop':False,'keyframes':keys,'previous_endpoint':'reference_corrected_back.png','expected_endpoint':'reference_corrected_back.png'})
    print(dest)
if __name__=='__main__':main()
