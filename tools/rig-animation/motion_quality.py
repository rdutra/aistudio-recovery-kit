"""Optional per-clip display-scale motion and protected-region contracts."""
import math
import cv2
import numpy as np
from PIL import Image

def validate(q,bones,w,h,count):
    if q is None:return
    if not isinstance(q,dict) or set(q)-{'display_scale','min_peak_changed_pixels','protected_regions','joint_excursions','visibility_tracks','max_detached_pixels'}:raise ValueError("Unknown motion quality constraint")
    scale=q.get('display_scale',1)
    if type(scale) not in (int,float) or not .1<=scale<=1:raise ValueError("Invalid display scale")
    def num(v,lo,hi):
        if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi:raise ValueError("Invalid motion quality number")
    num(q.get('min_peak_changed_pixels',0),0,w*h)
    if 'max_detached_pixels' in q:num(q['max_detached_pixels'],0,w*h)
    for r in q.get('protected_regions',[]):
        x,y,u,v=r['rect']
        if any(type(n)!=int for n in (x,y,u,v)) or not (0<=x<u<=w and 0<=y<v<=h):raise ValueError("Invalid protected rectangle")
        num(r.get('max_changed_pixels',0),0,(u-x)*(v-y))
    for r in q.get('joint_excursions',[]):
        if r['bone'] not in bones:raise ValueError("Unknown motion-quality bone")
        num(r['min_display_px'],0,max(w,h))
    for r in q.get('visibility_tracks',[]):
        if r['bone'] not in bones:raise ValueError("Unknown visibility bone")
        num(r['min_visible_frames'],1,count);num(r['min_hidden_frames'],1,count)
def evaluate(q,frames,worlds,visibilities):
    if q is None:return []
    scale=q.get('display_scale',1)
    w,h=frames[0].shape[1],frames[0].shape[0]
    def resize(f):return np.array(Image.fromarray(f).resize((max(1,round(w*scale)),max(1,round(h*scale))),Image.Resampling.NEAREST))
    first=resize(frames[0]);changed=[int(np.count_nonzero(np.any(resize(f)!=first,axis=2))) for f in frames]
    results=[]
    def record(name,ok,detail):results.append({'name':name,'status':'PASS' if ok else 'FAIL','detail':detail})
    peak=max(changed);minimum=q.get('min_peak_changed_pixels',0)
    record('display_scale_motion',peak>=minimum,{'scale':scale,'peak_changed_pixels':peak,'required':minimum,'distinct_frames':len({resize(f).tobytes() for f in frames})})
    if 'max_detached_pixels' in q:
        detached=[]
        for f in frames:
            n,_,stats,_=cv2.connectedComponentsWithStats((f[:,:,3]>0).astype(np.uint8),8)
            areas=stats[1:,cv2.CC_STAT_AREA]
            detached.append(int(areas.sum()-areas.max()) if len(areas) else 0)
        limit=q['max_detached_pixels'];peak=max(detached)
        record('detached_silhouette_pixels',peak<=limit,{'peak':peak,'limit':limit,'affected_frames':[i for i,n in enumerate(detached) if n>limit]})
    for r in q.get('protected_regions',[]):
        x,y,u,v=r['rect'];base=frames[0][y:v,x:u];n=max(int(np.count_nonzero(np.any(f[y:v,x:u]!=base,axis=2))) for f in frames);limit=r.get('max_changed_pixels',0)
        record('protected_region:'+r['id'],n<=limit,{'peak_changed_pixels':n,'limit':limit,'rect':r['rect']})
    for r in q.get('joint_excursions',[]):
        b=r['bone'];p=worlds[0][b][:2,2];distance=max(float(np.linalg.norm(m[b][:2,2]-p))*scale for m in worlds)
        record('joint_excursion:'+b,distance>=r['min_display_px'],{'display_px':round(distance,3),'minimum':r['min_display_px']})
    for r in q.get('visibility_tracks',[]):
        b=r['bone'];n=sum(v[b] for v in visibilities);h=len(visibilities)-n
        record('visibility_track:'+b,n>=r['min_visible_frames'] and h>=r['min_hidden_frames'],{'visible_frames':n,'hidden_frames':h})
    return results
