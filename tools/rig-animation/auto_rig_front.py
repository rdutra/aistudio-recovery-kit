"""Propose a front-facing weighted rig from a chroma-backed character image.

The proposal preserves visible art in the neutral pose. Joint placement and
occluded surfaces require artist review. No generative completion is performed.
"""
import argparse
import json
import math
import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

WIDTH, HEIGHT = 384, 576
ANCHOR = (192, 521)
NAMES = ("head_base", "shoulder_left", "shoulder_right", "elbow_left",
         "elbow_right", "wrist_left", "wrist_right", "hip_left", "hip_right",
         "knee_left", "knee_right", "ankle_left", "ankle_right", "hem")


from flat_mask import foreground, preview
from occlusion_repair import complete_torso


def extract(path, mask=None):
    rgba, box, _ = foreground(path, mask)
    return rgba, box


def analyze(path, mask=None, include_mask=False):
    rgba, box, method = foreground(path, mask)
    l, t, r, b = box
    h = b-t
    cx = (l+r)/2
    points = {"head_base": [cx, t+.205*h], "hem": [cx, t+.73*h]}
    for side, sign in (("left", -1), ("right", 1)):
        for name, dx, dy in (("shoulder", .09, .23), ("elbow", .125, .40),
                             ("wrist", .115, .51), ("hip", .052, .49),
                             ("knee", .048, .74), ("ankle", .045, .93)):
            points[name+"_"+side] = [cx+sign*dx*h, t+dy*h]
    return {**({"mask_png": preview(rgba)} if include_mask else {}), "method": method,
            "size": [rgba.shape[1], rgba.shape[0]], "bbox": box,
            "landmarks": {k: [round(x, 1), round(y, 1)] for k, (x,y) in points.items()},
            "warnings": ["Check joint positions, especially hands and knees.",
                         "Inspect the foreground mask and correct it with the brush if needed.",
                         "Hidden surfaces and hair behind shoulders require manual artwork when exposed."]}


def smooth(lo, hi, value):
    v = np.clip((value-lo)/(hi-lo), 0, 1)
    return v*v*(3-2*v)


def build(source, out, character, garment, landmarks=None, mask_path=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", character):
        raise ValueError("Character ID must use letters, numbers, underscores or hyphens")
    if garment not in ("trousers", "skirt"):
        raise ValueError("Select trousers or skirt")
    raw, box, method = foreground(source, mask_path)
    l,t,r,b = box
    points = landmarks or analyze(source, mask_path)["landmarks"]
    if set(points) != set(NAMES):
        raise ValueError("All named landmarks are required")
    for v in points.values():
        if not isinstance(v,list) or len(v)!=2 or not all(isinstance(n,(int,float)) and math.isfinite(n) for n in v):
            raise ValueError("Invalid landmark")
        if not l <= v[0] < r or not t <= v[1] < b:
            raise ValueError("Landmarks must lie within the foreground bounds")
    if not points["head_base"][1] < points["shoulder_left"][1] + (b-t)*.05:
        raise ValueError("Head base must be near or above shoulders")
    for side in ("left","right"):
        ys=[points[k+"_"+side][1] for k in ("shoulder","elbow","wrist")]
        legs=[points[k+"_"+side][1] for k in ("hip","knee","ankle")]
        if ys!=sorted(ys) or legs!=sorted(legs) or min(np.diff(ys))<2 or min(np.diff(legs))<2:
            raise ValueError("Joints must be ordered from top to bottom")
    if points["shoulder_left"][0]>=points["shoulder_right"][0] or points["hip_left"][0]>=points["hip_right"][0]:
        raise ValueError("Left and right refer to screen coordinates")
    scale = min((WIDTH-48)/(r-l), (ANCHOR[1]-40)/(b-t))
    nw, nh = max(2, round((r-l)*scale)), max(2, round((b-t)*scale))
    ox, oy = ANCHOR[0]-nw//2, ANCHOR[1]-nh
    # Resize the whole figure once, then quantize its visible colors.
    im = Image.fromarray(raw[t:b,l:r]).resize((nw,nh), Image.Resampling.LANCZOS)
    arr = np.array(im)
    mask = arr[:,:,3] >= 128
    colors = arr[mask,:3]
    if not len(colors):
        raise ValueError("Empty normalized foreground")
    strip = Image.fromarray(colors.reshape(1,-1,3))
    indexed = strip.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    arr[mask,:3] = np.array(indexed.convert("RGB"))[0]
    arr[:,:,3] = mask.astype(np.uint8)*255
    arr[~mask] = 0
    canvas = np.zeros((HEIGHT,WIDTH,4),np.uint8)
    canvas[oy:oy+nh,ox:ox+nw] = arr
    sx, sy = nw/(r-l), nh/(b-t)
    pts = {k: np.array([ox+(v[0]-l)*sx,oy+(v[1]-t)*sy]) for k,v in points.items()}
    y,x=np.indices((HEIGHT,WIDTH))
    visible=canvas[:,:,3]>0
    h=nh
    center=ANCHOR[0]
    hip=(pts["hip_left"]+pts["hip_right"])/2
    chest=np.array([center, hip[1]-.13*h])
    head=pts["head_base"]
    bones=[{"id":"root","joint":[0,0]},
           {"id":"pelvis","parent":"root","joint":hip.tolist(),"angle_limits":[-5,5]},
           {"id":"chest","parent":"pelvis","joint":(chest-hip).tolist(),"angle_limits":[-12,12]},
           {"id":"head","parent":"chest","joint":(head-chest).tolist(),"angle_limits":[-12,12]}]
    world={"root":np.array([0.,0.]),"pelvis":hip,"chest":chest,"head":head}
    for side in ("left","right"):
        for chain,parent in ((("shoulder","elbow","wrist"),"chest"),(("hip","knee","ankle"),"pelvis")):
            labels = ("upperarm","forearm","hand") if chain[0]=="shoulder" else ("thigh","shin","foot")
            prev=parent
            for name,label,limit in zip(chain,labels,((30,65,25) if parent=="chest" else (35,60,25))):
                bid=side+"_"+label
                pos=pts[name+"_"+side]
                bones.append({"id":bid,"parent":prev,"joint":(pos-world[prev]).tolist(),"angle_limits":[-limit,limit]})
                world[bid]=pos
                prev=bid
    owner=np.full((HEIGHT,WIDTH),"body",dtype=object)
    owner[(y < head[1]) & visible]="head"
    for side,sign in (("left",-1),("right",1)):
        sh,el,wr=(pts[n+"_"+side] for n in ("shoulder","elbow","wrist"))
        boundary=np.interp(y,[sh[1]-.02*h,el[1],wr[1]],
                           [sh[0]-sign*.025*h,el[0]-sign*.018*h,wr[0]-sign*.018*h])
        arm=(sign*(x-boundary)>0)&(y>=sh[1]-.02*h)&(y<=wr[1]+.10*h)&visible
        owner[arm]="arm_"+side
    leg_start=pts["hem"][1] if garment=="skirt" else hip[1]+.045*h
    split=(pts["knee_left"][0]+pts["knee_right"][0])/2
    for side,sign in (("left",-1),("right",1)):
        leg=(y>=leg_start)&(sign*(x-split)>=0)&visible
        owner[leg]="leg_"+side
    if garment=="skirt":
        # The skirt remains attached to the pelvis.
        pass
    out.mkdir(parents=True,exist_ok=False)
    parts=[]
    def save(name, region, bone, z, weights=None):
        a=np.where(region[:,:,None],canvas,0).astype(np.uint8)
        if name=="body":
            a=complete_torso(a,(owner=="arm_left")|(owner=="arm_right"))
        yy,xx=np.where(a[:,:,3]>0)
        if not len(xx):raise ValueError("Empty proposed part: "+name)
        x0,x1=max(0,int(xx.min())-1),min(WIDTH,int(xx.max())+2)
        y0,y1=max(0,int(yy.min())-1),min(HEIGHT,int(yy.max())+2)
        tile=a[y0:y1,x0:x1]
        Image.fromarray(tile).save(out/(name+".png"))
        part={"id":name,"bone":bone,"image":name+".png",
              "pivot":(world[bone]-[x0,y0]).tolist(),"z":z}
        if weights:
            hh,ww=tile.shape[:2]
            xxg=np.linspace(0,ww-1,max(2,math.ceil((ww-1)/7)+1))
            yyg=np.linspace(0,hh-1,max(2,math.ceil((hh-1)/7)+1))
            vs=[]
            for vy in yyg:
                for vx in xxg:
                    ws={k:float(v) for k,v in weights(vx+x0,vy+y0).items() if v>1e-10}
                    total=sum(ws.values())
                    vs.append({"xy":[float(vx),float(vy)],"weights":{k:v/total for k,v in ws.items()}})
            n=len(xxg);ts=[]
            for j in range(len(yyg)-1):
                for i in range(n-1):
                    k=j*n+i
                    ts.extend([[k,k+1,k+n],[k+1,k+n+1,k+n]])
            part["mesh"]={"vertices":vs,"triangles":ts}
        parts.append(part)
    def body_weights(px,py):
        w=1-smooth(hip[1]-.23*h,hip[1]-.04*h,py)
        return {"pelvis":1-w,"chest":w}
    save("body",owner=="body","pelvis",0,body_weights)
    save("head",owner=="head","head",3)
    for side in ("left","right"):
        el,wr=pts["elbow_"+side][1],pts["wrist_"+side][1]
        def arm_weights(px,py,side=side,el=el,wr=wr):
            e=smooth(el-.045*h,el+.045*h,py)
            w=smooth(wr-.025*h,wr+.025*h,py)
            return {side+"_upperarm":1-e,side+"_forearm":e*(1-w),side+"_hand":e*w}
        save(side+"_arm",owner=="arm_"+side,side+"_upperarm",2,arm_weights)
        kn,an=pts["knee_"+side][1],pts["ankle_"+side][1]
        def leg_weights(px,py,side=side,kn=kn,an=an):
            k=smooth(kn-.06*h,kn+.06*h,py)
            a=smooth(an-.035*h,an+.035*h,py)
            return {side+"_thigh":1-k,side+"_shin":k*(1-a),side+"_foot":k*a}
        save(side+"_leg",owner=="leg_"+side,side+"_thigh",1,leg_weights)
    palette=sorted(set(map(tuple,canvas[visible,:3].tolist())))
    if (0,255,0) in palette:
        raise ValueError("Chroma remains in the foreground")
    Image.fromarray(canvas).save(out/"reference.png")
    def dump(name,value):
        (out/name).write_text(json.dumps(value,indent=2,allow_nan=False)+"\n")
    dump("palette.json",{"colors":palette})
    dump("rig.json",{"schema_version":"1.1","character":character,"direction":"front",
         "canvas":[WIDTH,HEIGHT],"anchor":list(ANCHOR),"root_origin":[0,0],
         "palette":"palette.json","references":["reference.png"],
         "prop_ownership":"character_only","bones":bones,"parts":parts})
    count=24
    keys=[]
    for frame in range(count+1):
        phase=0 if frame in (0,count) else math.sin(2*math.pi*frame/count)
        poses={b["id"]:{} for b in bones}
        poses["head"]={"angle":1.0*phase}
        poses["chest"]={"angle":.65*phase}
        keys.append({"frame":frame,"bones":poses})
    dump("idle.json",{"schema_version":"1.1","id":character+"_idle_front","revision":"r001",
         "rig":"rig.json","action":"idle","fps":12,"frame_count":count,"columns":8,
         "loop":True,"keyframes":keys,"previous_endpoint":"reference.png"})
    dump("proposal.json",{"status":"REVIEW_REQUIRED","source":str(source),
         "garment":garment,"landmarks":points,"source_bbox":box,
         "mask_method":method,
         "warnings":analyze(source, mask_path)["warnings"]+[
          "Hidden torso pixels receive a conservative palette-matched repair. Inspect and paint missing artwork in the rig editor.",
          "Review neutral reconstruction, mesh folding and motion before approval."]})
    return {"clip":str(out/"idle.json"),"rig":str(out/"rig.json"),"status":"REVIEW_REQUIRED"}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("operation",choices=("analyze","build"))
    parser.add_argument("source",type=Path)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--character")
    parser.add_argument("--garment",choices=("trousers","skirt"),default="trousers")
    parser.add_argument("--landmarks",type=Path)
    parser.add_argument("--mask",type=Path)
    parser.add_argument("--mask-preview",action="store_true")
    args=parser.parse_args()
    try:
        if args.operation=="analyze":
            result=analyze(args.source,args.mask,args.mask_preview)
        else:
            if not args.output or not args.character:parser.error("build requires --output and --character")
            points=json.loads(args.landmarks.read_text()) if args.landmarks else None
            result=build(args.source,args.output,args.character,args.garment,points,args.mask)
        print(json.dumps(result,allow_nan=False))
    except (ValueError,OSError,KeyError) as exc:
        parser.exit(2,str(exc)+"\n")


if __name__=="__main__":
    main()
