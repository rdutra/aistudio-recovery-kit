"""Deterministic, reviewable chained-sprite registration and endpoint reconciliation."""
import hashlib
import cv2
import numpy as np


def metrics(a,b):
    am=a[:,:,3]>0; bm=b[:,:,3]>0; common=am&bm; union=am|bm
    return {'silhouette_iou':float(common.sum()/max(1,union.sum())),
            'overlap_rgb_mae':float(np.abs(a[common,:3].astype(np.int16)-b[common,:3].astype(np.int16)).mean()) if common.any() else 255.,
            'different_visible_pixels':int(np.any(a!=b,axis=2)[union].sum())}


def fit_transform(src,ref,dst_anchor):
    """Search one uniform scale and integer source anchor against actual decoded pixels."""
    h,w=ref.shape[:2]; dest=np.asarray(dst_anchor,float)
    def bbox(a):
        y,x=np.where(a[:,:,3]>0)
        if not len(x): raise ValueError('Cannot register empty foreground')
        return np.array([x.min(),y.min(),x.max()+1,y.max()+1],float)
    sb,tb=bbox(src),bbox(ref); sc=(sb[:2]+sb[2:])/2; tc=(tb[:2]+tb[2:])/2
    base=float(np.median((tb[2:]-tb[:2])/(sb[2:]-sb[:2]))); best=None
    def test(s,ax,ay):
        nonlocal best
        offset=dest-s*np.array([ax,ay]); a=cv2.warpAffine(src,np.float32([[s,0,offset[0]],[0,s,offset[1]]]),(w,h),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=(0,0,0,0)); m=metrics(a,ref); score=m['silhouette_iou']-.15*m['overlap_rgb_mae']/255
        if best is None or score>best[0]: best=(score,float(s),int(ax),int(ay),m)
    for s in np.linspace(base*.88,base*1.12,19):
        guess=np.rint(sc+(dest-tc)/s).astype(int)
        for dx in (-8,0,8):
            for dy in (-8,0,8): test(s,guess[0]+dx,guess[1]+dy)
    _,s0,x0,y0,_=best
    for s in np.linspace(s0*.98,s0*1.02,9):
        guess=np.rint(np.array([x0,y0])+(dest-tc)*(1/s-1/s0)).astype(int)
        for dx in (-3,0,3):
            for dy in (-3,0,3): test(s,guess[0]+dx,guess[1]+dy)
    _,s,x,y,m=best
    return {'scale':s,'source_anchor_px':[x,y],**m}


def reconcile(frames,ref,palette,map_palette,blend_frames=6,loop=False):
    """Lock exact first pose; fade RGB residual on shared foreground, never alter motion masks of other frames."""
    raw=[np.asarray(f).copy() for f in frames]; first=metrics(raw[0],ref); last=metrics(raw[-1],ref)
    report={'raw_first':first,'raw_last':last,'blend_frames':blend_frames,'modified_frames':[], 'status':'SKIPPED','method':'palette-quantized endpoint RGB residual; original motion alpha retained except exact opening frame'}
    compatible=lambda m:m['silhouette_iou']>=.90 and m['overlap_rgb_mae']<=25
    allowed=set(map(tuple,palette)); colors=set(map(tuple,ref[ref[:,:,3]==255,:3]))
    if not np.isin(ref[:,:,3],[0,255]).all() or np.any(ref[ref[:,:,3]==0,:3]) or not colors<=allowed:
        report['reason']='Endpoint must already have binary alpha, zero transparent RGB and exact approved palette'; return raw,report
    if not compatible(first) or len(raw)<2:
        report['reason']='Raw opening pose outside compatibility limits (IoU >= .90, RGB MAE <= 25), or insufficient frames'; return raw,report
    result=[a.copy() for a in raw]; result[0]=ref.copy(); n=min(blend_frames,max(0,(len(raw)-1)//2) if loop else len(raw)-1)
    def adjust(i,base,weight):
        a=raw[i]; common=(a[:,:,3]>0)&(base[:,:,3]>0)&(ref[:,:,3]>0); delta=ref[:,:,:3].astype(np.float32)-base[:,:,:3].astype(np.float32); rgb=a[:,:,:3].copy(); rgb[common]=np.clip(np.rint(rgb[common]+weight*delta[common]),0,255).astype(np.uint8); result[i][:,:,:3]=map_palette(rgb,a[:,:,3],palette)
    for i in range(1,n+1): adjust(i,raw[0],1-i/(n+1))
    if loop and compatible(last):
        for j in range(n): adjust(len(raw)-1-j,raw[-1],(n-j)/(n+1))
        report['loop_tail_reconciled']=True
    else: report['loop_tail_reconciled']=False
    report.update(status='APPLIED',modified_frames=[i for i,(a,b) in enumerate(zip(raw,result)) if not np.array_equal(a,b)],raw_first_sha256=hashlib.sha256(raw[0].tobytes()).hexdigest(),raw_last_sha256=hashlib.sha256(raw[-1].tobytes()).hexdigest(),final_first=metrics(result[0],ref),final_last=metrics(result[-1],ref),first_step=metrics(result[0],result[1]),seam=metrics(result[-1],result[0]))
    return result,report
