"""Conservative palette-preserving completion of hidden torso pixels.
Only adds pixels known to be covered by a higher layer at rest. Artist review
is still required: the hidden garment shape/color cannot be inferred exactly.
"""
import argparse
import base64
import io
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from render_rig_animation import load_job, render_frame, transform, point


def complete_torso(tile, covered):
    result = tile.copy()
    opaque = tile[:,:,3] > 0
    ys, xs = np.where(opaque)
    if not len(xs):
        return result
    rows = {}
    for y in range(int(ys.min()), int(ys.max())+1):
        xx = np.flatnonzero(opaque[y])
        if len(xx):
            rows[y] = (int(xx[0]), int(xx[-1]), len(xx))
    # Infer the garment edge only from relatively complete rows. Interior
    # holes are always candidates if a foreground attachment covers them.
    wide = np.percentile([v[2] for v in rows.values()], 70)
    reliable = [y for y,v in rows.items() if v[2]>=max(3,wide*.72)]
    if not reliable:
        return result
    # The intact neck/shoulder rows anchor the upper contour.
    head = min(rows)
    reliable = sorted(set(reliable + [y for y in rows if y <= head+max(2,round((max(rows)-head)*.055))]))
    for y,(left,right,_) in rows.items():
        lo = min(left, round(np.interp(y,reliable,[rows[i][0] for i in reliable])))
        hi = max(right, round(np.interp(y,reliable,[rows[i][1] for i in reliable])))
        source = np.flatnonzero(opaque[y])
        for x in range(max(0,lo), min(tile.shape[1],hi+1)):
            if covered[y,x] and not opaque[y,x]:
                nearest = source[np.argmin(abs(source-x))]
                result[y,x] = tile[y,nearest]
    # Smooth only synthesized pixels to avoid stretching individual noisy edge
    # pixels into horizontal stripes. Snap colors back to existing torso swatches.
    added = (result[:,:,3]>0) & ~opaque
    if np.any(added):
        rgb=result[:,:,:3].copy()
        # Extend edge colors into surrounding transparent pixels before filtering.
        _,labels=cv2.distanceTransformWithLabels((result[:,:,3]==0).astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
        lookup=np.zeros((int(labels.max())+1,3),np.uint8)
        valid=result[:,:,3]>0
        lookup[labels[valid]]=rgb[valid]
        extended=lookup[labels]
        smoothed=cv2.medianBlur(extended,9)[added].astype(np.int32)
        palette=np.unique(tile[opaque,:3],axis=0).astype(np.int32)
        # Chunk to bound temporary memory for large sprites.
        values=[]
        for i in range(0,len(smoothed),512):
            delta=smoothed[i:i+512,None,:]-palette[None,:,:]
            values.append(palette[np.argmin(np.sum(delta*delta,axis=2),axis=1)])
        result[added,:3]=np.concatenate(values).astype(np.uint8)
    return result


def propose(job, part_id):
    p, _, tile = next((v for v in job["parts"] if v[0]["id"]==part_id))
    target = job["bind"][p["bone"]] @ transform(-point(p["pivot"]))
    cover = np.zeros(tile.shape[:2],np.uint8)
    for other, _, image in job["parts"]:
        if other["z"]<=p["z"] or "arm" not in other["id"].lower():
            continue
        attachment = job["bind"][other["bone"]] @ transform(-point(other["pivot"]))
        rel = np.linalg.inv(target) @ attachment
        cover |= cv2.warpAffine(image[:,:,3],rel[:2],(tile.shape[1],tile.shape[0]),flags=cv2.INTER_NEAREST)
    return complete_torso(tile,cover>0)


def png(a):
    b=io.BytesIO();Image.fromarray(a).save(b,format="PNG")
    return base64.b64encode(b.getvalue()).decode()


def stress(job):
    # Isolated shoulder and elbow limit poses, not animation edits.
    original=job["poses"]
    neutral={k:[0.,0.,0.] for k in job["bones"]}
    frames=[]; findings=[]
    try:
        for bid,b in job["bones"].items():
            if not any(t in bid.lower() for t in ("upperarm","forearm","shoulder","elbow")):
                continue
            for angle in b.get("angle_limits",[-30,30]):
                pose={k:v.copy() for k,v in neutral.items()};pose[bid][2]=angle
                job["poses"]=[pose for _ in original]
                image,_,issues=render_frame(job,0)
                # Count enclosed transparent areas, excluding exterior background.
                bg=(image[:,:,3]==0).astype(np.uint8)
                n,labels,stats,_=cv2.connectedComponentsWithStats(bg,8)
                boundary=set(np.concatenate((labels[0],labels[-1],labels[:,0],labels[:,-1])).tolist())
                holes=sum(int(stats[i,cv2.CC_STAT_AREA]) for i in range(1,n) if i not in boundary)
                findings.append({"bone":bid,"angle":angle,"enclosed_transparent_pixels":holes,"geometry_issues":issues})
                if len(frames)<12:
                    im=Image.fromarray(image);im.thumbnail((144,216),Image.Resampling.NEAREST);frames.append(im)
    finally:
        job["poses"]=original
    if not frames:
        return {"poses":findings,"preview":None}
    cols=min(4,len(frames));w,h=frames[0].size
    sheet=Image.new("RGBA",(w*cols,h*((len(frames)+cols-1)//cols)))
    for i,im in enumerate(frames):sheet.paste(im,((i%cols)*w,(i//cols)*h))
    return {"poses":findings,"preview":png(np.array(sheet))}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("clip",type=Path);parser.add_argument("part",nargs="?")
    parser.add_argument("--stress",action="store_true")
    parser.add_argument("--validate-layer",type=Path)
    args=parser.parse_args()
    job=load_job(args.clip)
    if args.validate_layer:
        _,_,tile=next(v for v in job["parts"] if v[0]["id"]==args.part)
        with Image.open(args.validate_layer) as im: old=np.array(im.convert("RGBA"))
        if old.shape!=tile.shape: raise ValueError("Layer dimensions cannot change")
        if not np.isin(tile[:,:,3],[0,255]).all(): raise ValueError("Use binary alpha")
        if np.any(tile[tile[:,:,3]==0,:3]): raise ValueError("Transparent pixels must have zero RGB")
        for key,frame in (("previous_endpoint",0),("expected_endpoint",job["count"]-1)):
            if job["clip"].get(key):
                expected=np.array(Image.open(args.clip.parent/job["clip"][key]).convert("RGBA"))
                if not np.array_equal(expected,render_frame(job,frame)[0]): raise ValueError("Repair changes a constrained endpoint")
        print(json.dumps({"changed_pixels":int(np.count_nonzero(np.any(old!=tile,axis=2))),"stress":stress(job)}));return
    if args.stress:
        print(json.dumps(stress(job)));return
    p,_,tile=next(v for v in job["parts"] if v[0]["id"]==args.part)
    result=propose(job,args.part)
    print(json.dumps({"image":png(result),"added":int(np.count_nonzero((result[:,:,3]>0)&(tile[:,:,3]==0))) }))

if __name__=="__main__":main()
