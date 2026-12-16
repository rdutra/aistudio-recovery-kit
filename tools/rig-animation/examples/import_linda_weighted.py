"""Create a non-production hybrid standing-right candidate from Linda's reviewed art.
Does not execute the game generator or modify its assets. Reuses only segmentation helpers.
"""
import ast,json,math,sys
from pathlib import Path
import numpy as np,cv2
from PIL import Image
def main():
    root=Path.home()/'AIStudio'
    game=Path.home()/'dev/personal/the_third_interface'
    src=game/'assets/art/characters/linda_r005_rig/originals/generate.py'
    dest=Path(sys.argv[1]).resolve()
    if dest.exists():raise ValueError("Candidate directory already exists")
    ref=root/'outputs/animation-inputs/flat-style-20261206/canonical-references/linda-r005'
    tree=ast.parse(src.read_text())
    names={'smooth','rotation','srcview','rgba_mask','poly','side_parts'}
    subset=ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names],type_ignores=[])
    ns={'np':np,'cv2':cv2,'Image':Image,'REF':ref,'W':384,'H':576}
    exec(compile(subset,str(src),'exec'),ns)
    a,body,leg,arm,bag,js,arms,sign=ns['side_parts']('right')
    hip,knee,ankle=js;should,elbow,wrist=arms
    dest.mkdir(parents=True)
    def dump(name,obj): (dest/name).write_text(json.dumps(obj,indent=2)+'\n')
    parts=[];colors=set()
    def part(name,img,bone,pivot,z,mesh=False):
        img=img.copy();img[img[:,:,3]==0,:3]=0
        if not np.isin(img[:,:,3],[0,255]).all():raise ValueError("Expected binary alpha")
        Image.fromarray(img).save(dest/(name+'.png'))
        colors.update(tuple(map(int,c)) for c in np.unique(img[img[:,:,3]>0,:3],axis=0))
        p={'id':name,'bone':bone,'pivot':list(map(float,pivot)),'z':z,'image':name+'.png'}
        if mesh:
            ys,xs=np.where(img[:,:,3]>0);x0,x1=xs.min()-1,xs.max()+1;y0,y1=ys.min()-1,ys.max()+1
            xx=np.linspace(x0,x1,max(2,math.ceil((x1-x0)/6)+1));yy=np.linspace(y0,y1,max(2,math.ceil((y1-y0)/6)+1))
            vs=[]
            for y in yy:
                for x in xx:
                    w1=float(ns['smooth'](elbow[1]-13,elbow[1]+13,y));w2=float(ns['smooth'](wrist[1]-9,wrist[1]+9,y))
                    weights={k:w for k,w in zip(('upperarm','forearm','hand'),(1-w1,w1*(1-w2),w1*w2)) if w>0}
                    vs.append({'xy':[float(x),float(y)],'weights':weights})
            ts=[];n=len(xx)
            for j in range(len(yy)-1):
                for i in range(n-1):
                    k=j*n+i;ts.extend([[k,k+1,k+n],[k+1,k+n+1,k+n]])
            p['mesh']={'vertices':vs,'triangles':ts}
        parts.append(p)
    part('trousers',leg,'pelvis',hip,0)
    part('torso',body,'pelvis',hip,1)
    part('bag',bag,'pelvis',hip,2)
    part('arm',arm,'upperarm',should,3,True)
    Image.fromarray(a).save(dest/'reference.png')
    dump('palette.json',{'colors':sorted(colors)})
    bones=[{'id':'pelvis','joint':[0,0]},{'id':'upperarm','parent':'pelvis','joint':(should-hip).tolist(),'angle_limits':[-25,25]},{'id':'forearm','parent':'upperarm','joint':(elbow-should).tolist(),'angle_limits':[-65,65]},{'id':'hand','parent':'forearm','joint':(wrist-elbow).tolist(),'angle_limits':[-25,25]}]
    dump('rig.json',{'schema_version':'1.1','character':'linda','direction':'right','canvas':[384,576],'anchor':[192,521],'root_origin':hip.tolist(),'palette':'palette.json','references':['reference.png'],'prop_ownership':'character_only','bones':bones,'parts':parts})
    keys=[{'frame':f,'bones':{'pelvis':{},'upperarm':{'angle':u},'forearm':{'angle':v},'hand':{'angle':w}}} for f,u,v,w in [(0,0,0,0),(6,-8,-12,3),(12,-3,-5,-2),(18,0,0,0)]]
    dump('clip.json',{'schema_version':'1.1','id':'standing_arm_mesh_test','revision':'r001','rig':'rig.json','action':'gesture','fps':12,'frame_count':18,'columns':6,'loop':True,'keyframes':keys})
    print(dest)
if __name__=='__main__':main()
