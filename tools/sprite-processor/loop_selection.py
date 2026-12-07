"""Rank interior cycle boundaries; exclusive terminal sample, no invented frames."""
import cv2
import numpy as np

def rank_cycles(frames, fps, options):
    # Coarse registered alpha + RGB features, never independent bbox alignment.
    features=[]
    for frame in frames:
        a=np.asarray(frame)
        f=cv2.resize(a.astype(np.float32)/255,(96,144),interpolation=cv2.INTER_AREA)
        features.append(f)
    f=np.stack(features)
    n=len(f)
    if n<4:return []
    lo=max(3,round(options.get("min_seconds",.8)*fps))
    hi=min(n-1,round(options.get("max_seconds",1.6)*fps))
    guard=int(options.get("guard_frames",2))
    weights=np.array([.25,.25,.25,1.0],np.float32)
    def delta(a,b):return float(np.mean(np.abs(a-b)*weights))
    motion=np.array([delta(a,b) for a,b in zip(f,f[1:])])
    candidates=[]
    for s in range(guard,n-lo-guard):
        for e in range(s+lo,min(n-guard,s+hi+1)):
            m=motion[s:e]
            if np.mean(m)<.001 or np.percentile(m,20)<.0005:continue
            pose=delta(f[s],f[e])
            velocity=delta(f[s+1]-f[s],f[e+1]-f[e]) if e+1<n else delta(f[s]-f[s-1],f[e]-f[e-1])
            seam=delta(f[e-1],f[s])
            ratio=seam/max(float(np.median(m)),1e-6)
            score=(pose+.5*velocity)/max(float(np.mean(m)),1e-6)+.3*abs(ratio-1)
            candidates.append(dict(start=s,end_exclusive=e,score=score,pose_error=pose,velocity_error=velocity,seam_ratio=ratio,mean_motion=float(np.mean(m)),duration_seconds=(e-s)/fps))
    return sorted(candidates,key=lambda c:c["score"])[:12]
