"""Trim only verified static endpoint holds; retain all interior action frames."""
import numpy as np
from continuity import metrics
VERSION='endpoint-hold-trim-v1'

def select(frames,start,end,fps):
    if fps<=0 or len(frames)<9 or np.array_equal(start,end):raise ValueError('Trim requires a distinct-pose one-shot with sufficient frames')
    def close(a,b):
        m=metrics(a,b);return m['silhouette_iou']>=.97 and m['overlap_rgb_mae']<=5
    def still(a,b):
        m=metrics(a,b);return m['silhouette_iou']>=.985 and m['overlap_rgb_mae']<=3
    if not close(frames[0],start) or not close(frames[-1],end):raise ValueError('Source endpoints are not stable and canonical-compatible')
    head=1
    while head<len(frames) and close(frames[head],start) and still(frames[head-1],frames[head]):head+=1
    tail=len(frames)-1
    while tail>0 and close(frames[tail-1],end) and still(frames[tail-1],frames[tail]):tail-=1
    buffer=max(4,int(round(fps*.25))) # Preserve independent endpoint reconciliation windows.
    lo=max(0,head-buffer);hi=min(len(frames),tail+buffer)
    if tail<=head or hi-lo<7 or len(frames)-(hi-lo)<max(2,int(round(fps*.25))):raise ValueError('No substantial independently verified endpoint holds to trim')
    if not close(frames[lo],start) or not close(frames[hi-1],end):raise ValueError('Trimmed endpoints incompatible')
    return list(range(lo,hi)),{'version':VERSION,'source_frame_count':len(frames),'source_fps':fps,'stationary_head_frames':head,'stationary_tail_frames':len(frames)-tail,'kept_source_range':[lo,hi],'removed_head_frames':lo,'removed_tail_frames':len(frames)-hi,'retained_frame_count':hi-lo,'source_duration_seconds':len(frames)/fps,'duration_seconds':(hi-lo)/fps,'interior_action_source_range':[head,tail],'method':'Contiguous crop of original exported frames; no interpolation, retiming, rig, mesh or synthesized movement. Exact canonical endpoint reconciliation only.'}
