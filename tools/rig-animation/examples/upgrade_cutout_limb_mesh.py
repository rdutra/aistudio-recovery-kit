"""Upgrade the old segmented father gait to continuous weighted limbs.
Preserve skeleton, gait keys, foot contact tracks and canonical reference.
"""
import json,sys,math,shutil
from pathlib import Path
import numpy as np,cv2
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from render_rig_animation import load_job,transform,point

def smooth(a,b,y):
    t=max(0,min(1,(y-a)/(b-a)));return t*t*(3-2*t)

def main(src,dest,revision):
    job=load_job(src);clip=job['clip'];rig=job['rig'];dest.mkdir(parents=True,exist_ok=False)
    g=json.loads(json.dumps(rig));g['schema_version']='1.1'
    g['palette']=str(job['palette_path']);g['references']=[str(p) for p in job['refs']]
    parts=[];textures={p['id']:(p,a) for p,_,a in job['parts']}
    # The old palette included a dark green chroma fringe. Replace only
    # that exact swatch with nearest valid opaque source color.
    def despill(a):
        a=a.copy();bad=(a[:,:,3]>0)&np.all(a[:,:,:3]==[13,47,20],axis=2)
        if bad.any():
            good=(a[:,:,3]>0)&~bad
            _,labels=cv2.distanceTransformWithLabels((~good).astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
            lut=np.zeros((int(labels.max())+1,3),np.uint8);lut[labels[good]]=a[good,:3]
            a[bad,:3]=lut[labels[bad]]
        a[a[:,:,3]==0,:3]=0;return a
    def save(name,a,bone,pivot,z,mesh=None):
        Image.fromarray(a).save(dest/(name+'.png'))
        p={'id':name,'image':name+'.png','bone':bone,'pivot':pivot,'z':z}
        if mesh:p['mesh']=mesh
        parts.append(p)
    w,h=job['w'],job['h']
    sides=('far','near') if 'far_thigh' in textures else ('screen_left','screen_right')
    for side in sides:
        for chain,labels,z in [('leg',('thigh','shin','foot'),0 if side==sides[0] else 5),('arm',('upperarm','forearm','hand'),3 if side==sides[0] else 10)]:
            ids=[side+'_'+v for v in labels]
            a=np.zeros((h,w,4),np.uint8)
            for bid in ids:
                p,img=textures[bid];m=job['bind'][bid]@transform(-point(p['pivot']))
                warp=cv2.warpAffine(despill(img),m[:2],(w,h),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT)
                mask=warp[:,:,3]>0;a[mask]=warp[mask]
            yy,xx=np.where(a[:,:,3]>0)
            x0=max(0,int(xx.min())-2);x1=min(w,int(xx.max())+3);y0=max(0,int(yy.min())-2);y1=min(h,int(yy.max())+3)
            a=a[y0:y1,x0:x1].copy()
            p0,p1,p2=[job['bind'][b][:2,2] for b in ids]
            # Smooth blend bands around elbow/knee and wrist/ankle.
            # The distal shoe and sole remain fully foot-weighted.
            band1=42 if chain=='leg' else 24;band2=17 if chain=='leg' else 12
            xs=np.linspace(0,a.shape[1]-1,math.ceil((a.shape[1]-1)/5)+1)
            ys=np.linspace(0,a.shape[0]-1,math.ceil((a.shape[0]-1)/5)+1)
            vertices=[]
            for y in ys:
                for x in xs:
                    gy=y+y0;w1=smooth(p1[1]-band1,p1[1]+band1,gy);w2=smooth(p2[1]-45,p2[1]+5,gy) if chain=='leg' else smooth(p2[1]-band2,p2[1]+band2,gy)
                    weights={k:float(v) for k,v in zip(ids,(1-w1,w1*(1-w2),w1*w2)) if v>1e-12}
                    vertices.append({'xy':[float(x),float(y)],'weights':weights})
            n=len(xs);tri=[]
            for j in range(len(ys)-1):
                for i in range(n-1):
                    k=j*n+i
                    # A grid over a boot-shaped silhouette otherwise includes
                    # empty space far beyond the ankle (and meaningless folds).
                    xa=max(0,int(math.floor(xs[i]))-1);xb=min(a.shape[1],int(math.ceil(xs[i+1]))+2)
                    ya=max(0,int(math.floor(ys[j]))-1);yb=min(a.shape[0],int(math.ceil(ys[j+1]))+2)
                    if a[ya:yb,xa:xb,3].any():tri.extend([[k,k+1,k+n],[k+1,k+n+1,k+n]])
            save(side+'_'+chain,a,ids[0],[float(p0[0]-x0),float(p0[1]-y0)],z,{'vertices':vertices,'triangles':tri})
    p,a=textures['torso_head'];save('torso_head',despill(a),'torso',p['pivot'],9)
    g['parts']=parts
    c=json.loads(json.dumps(clip));c.update(schema_version='1.1',revision=revision,rig='rig.json',motion_quality={'max_detached_pixels':0,'display_scale':.61})
    for k in ('previous_endpoint','expected_endpoint'):
        if c.get(k):c[k]=str((src.parent/c[k]).resolve())
    (dest/'rig.json').write_text(json.dumps(g,indent=2)+'\n')
    (dest/'clip.json').write_text(json.dumps(c,indent=2)+'\n')
    print('Continuous limbs',[(p['id'],len(p.get('mesh',{}).get('vertices',[]))) for p in parts])
if __name__=='__main__':main(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),sys.argv[3])
