"""Bounded idle recovery from genuine generated frames, never synthetic motion."""
import numpy as np
from continuity import metrics
VERSION='idle-segment-v1'

def select(frames,start,end,fps,localize=False):
    if not np.array_equal(start,end) or fps<=0:raise ValueError('Idle recovery requires identical canonical endpoints')
    y,x=np.where(start[:,:,3]>0);top,bottom=int(y.min()),int(y.max()+1);h=bottom-top
    cut=top+int(.58*h);band=6
    def close(a,b,iou,mae):
        m=metrics(a,b);return m['silhouette_iou']>=iou and m['overlap_rgb_mae']<=mae
    good=[];prepared=[]
    for f in frames:
        # Retain only original generated motion. In localization mode the
        # lower body is original canonical artwork, not warped or animated.
        candidate=f.copy();seam=True
        if localize:
            seam=np.array_equal(f[cut-band:cut+band,:,3],start[cut-band:cut+band,:,3]) and close(f[cut-band:cut+band],start[cut-band:cut+band],.995,3)
            candidate[cut:]=start[cut:]
        feet=close(candidate[bottom-max(12,int(.10*h)):],start[bottom-max(12,int(.10*h)):],.97,7)
        stable=close(candidate,start,.955,12) and feet and seam
        good.append(stable);prepared.append(candidate)
    runs=[];a=0
    for i,ok in enumerate(good+[False]):
        if not ok:
            if i-a>=max(9,int(fps)):runs.append((a,i))
            a=i+1
    options=[]
    for a,b in runs:
        for lo in range(a,b-max(9,int(fps))+1):
            for hi in range(lo+max(9,int(fps)),min(b,lo+int(fps*3)+1)+1):
                fs=prepared[lo:hi]
                if not close(fs[0],start,.975,7) or not close(fs[-1],end,.975,7):continue
                if not close(fs[0],fs[-1],.98,5):continue
                if any(not close(u,v,.96,8) for u,v in zip(fs,fs[1:])):continue
                # Do not manufacture motion or return a static image as a loop.
                if max((np.count_nonzero(np.any(f!=fs[0],axis=2)) for f in fs),default=0)<max(20,int(len(y)*.002)):continue
                options.append((hi-lo,lo,hi))
    if not options:raise ValueError('No contiguous quiet generated idle segment with compatible endpoints and measurable motion')
    _,lo,hi=max(options,key=lambda t:(t[0],-t[1]));ids=list(range(lo,hi));info={'version':VERSION,'method':'generated upper-body frames over unchanged canonical lower body' if localize else 'contiguous original generated frames','kept_source_range':[lo,hi],'source_frame_count':len(frames),'retained_frame_count':len(ids),'fps':fps,'duration_seconds':(len(ids)-1)/fps,'localized':localize,'cut_y':cut if localize else None,'seam_band_px':band if localize else None,'no_synthetic_motion':True}
    return [prepared[i] for i in ids],ids,info
