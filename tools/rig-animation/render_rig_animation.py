#!/usr/bin/env python3
"""CPU-only deterministic cutout rig renderer. No image or video synthesis."""
from __future__ import annotations
import argparse, hashlib, json, math, shutil, sys
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw

from motion_quality import validate as validate_motion, evaluate as evaluate_motion
from weighted_mesh import validate as validate_mesh, deform as deform_mesh, raster as raster_mesh

VERSION = "1.1"
GREEN = (0,255,0)

class RigError(ValueError):
    pass

def read(path):
    return json.loads(path.read_text())

def write(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False)+"\n")

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def resolve(base, value):
    return (base / value).expanduser().resolve()

def name(value):
    import re
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",value):
        raise RigError("Unsafe or invalid identifier: "+str(value))
    return value

def point(value):
    if not isinstance(value,list) or len(value)!=2 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in value):
        raise RigError("Expected finite [x,y] coordinates")
    return np.array(value,dtype=float)

def transform(xy, angle=0):
    if not isinstance(angle,(int,float)) or isinstance(angle,bool) or not math.isfinite(angle):
        raise RigError("Angle must be finite")
    a=math.radians(angle); c,s=math.cos(a),math.sin(a)
    return np.array([[c,-s,xy[0]],[s,c,xy[1]],[0,0,1]],dtype=float)

def integer(value, lo, hi, label):
    if type(value)!=int or not lo<=value<=hi:
        raise RigError(f"{label} must be integer {lo}..{hi}")
    return value

def load_rgba(path):
    with Image.open(path) as im:
        if im.mode!="RGBA": raise RigError(f"Part must be RGBA: {path}")
        a=np.array(im)
    if not np.isin(a[:,:,3],[0,255]).all(): raise RigError(f"Non-binary alpha: {path}")
    if np.any(a[a[:,:,3]==0,:3]): raise RigError(f"Transparent RGB must be zero: {path}")
    if not np.any(a[:,:,3]): raise RigError(f"Empty part: {path}")
    if np.any(np.all(a[:,:,:3]==GREEN,axis=2)&(a[:,:,3]>0)): raise RigError(f"Chroma in foreground: {path}")
    return a

def load_job(clip_path):
    clip=read(clip_path)
    if clip.get("schema_version") not in ("1.0","1.1"): raise RigError("Unknown clip schema")
    rig_path=resolve(clip_path.parent,clip["rig"]); rig=read(rig_path)
    if rig.get("schema_version") not in ("1.0","1.1"): raise RigError("Unknown rig schema")
    for value in (rig["character"],rig["direction"],clip["id"],clip["revision"]): name(value)
    w,h=[integer(v,16,2048,"canvas dimension") for v in rig["canvas"]]
    anchor=point(rig["anchor"]); origin=point(rig["root_origin"])
    if not (0<=anchor[0]<w and 0<=anchor[1]<h): raise RigError("Anchor outside canvas")
    bones={}
    for b in rig["bones"]:
        bid=name(b["id"])
        if bid in bones or (b.get("parent") is not None and b["parent"] not in bones):
            raise RigError("Duplicate bone or parent must precede child")
        point(b["joint"]); transform([0,0],b.get("rest_angle",0))
        if "angle_limits" in b:
            lo,hi=point(b["angle_limits"])
            if lo>hi: raise RigError("Inverted angle limits")
        bones[bid]=b
    if not bones or sum(b.get("parent") is None for b in bones.values())!=1: raise RigError("Exactly one root bone required")
    palette_path=resolve(rig_path.parent,rig["palette"])
    raw_colors=read(palette_path)["colors"]
    if not raw_colors or any(not isinstance(c,list) or len(c)!=3 or any(type(v)!=int or not 0<=v<=255 for v in c) for c in raw_colors): raise RigError("Invalid palette")
    palette={tuple(c) for c in raw_colors}
    if GREEN in palette: raise RigError("Chroma must not be in palette")
    parts=[]; seen=set(); meshes={}; bind={}
    for bid,b in bones.items():
        bind[bid]=(bind[b["parent"]] if b.get("parent") else transform(origin))@transform(point(b["joint"]),b.get("rest_angle",0))
    for p in rig["parts"]:
        pid=name(p["id"])
        if pid in seen or p["bone"] not in bones: raise RigError("Duplicate part or unknown bone")
        seen.add(pid); path=resolve(rig_path.parent,p["image"]); a=load_rgba(path)
        if any(tuple(c) not in palette for c in np.unique(a[a[:,:,3]>0,:3],axis=0)): raise RigError(f"Unapproved part colors: {path}")
        point(p["pivot"]); integer(p["z"],-10000,10000,"z")
        if "mesh" in p:
            if rig["schema_version"]!="1.1":raise RigError("Weighted meshes require rig schema 1.1")
            mesh=validate_mesh(p["mesh"],bones,a.shape)
            # A rest-space mesh must cover every visible texture pixel.
            covered,folded=raster_mesh(a,mesh,mesh[0],a.shape[1],a.shape[0])
            if folded or not np.array_equal(covered,a):raise RigError("Mesh must cover the exact visible texture: "+pid)
            meshes[pid]=mesh
        parts.append((p,path,a))
    if not parts: raise RigError("No artwork parts")
    refs=[resolve(rig_path.parent,p) for p in rig["references"]]
    if not refs or any(not p.is_file() for p in refs): raise RigError("Reference artwork required")
    fps=integer(clip["fps"],1,30,"fps"); count=integer(clip["frame_count"],2,240,"frame_count")
    cols=integer(clip.get("columns",8),1,32,"columns")
    if cols*w*math.ceil(count/cols)*h>100_000_000: raise RigError("Atlas exceeds 100 megapixels")
    if type(clip["loop"])!=bool: raise RigError("loop must be boolean")
    keys=clip["keyframes"]; end=count if clip["loop"] else count-1
    times=[integer(k["frame"],0,end,"keyframe") for k in keys]
    if not times or times[0]!=0 or times[-1]!=end or times!=sorted(set(times)): raise RigError("Keyframes must start at 0, end at terminal frame, and strictly increase")
    poses=[]; visibility_keys=[]
    for k in keys:
        if set(k["bones"])!=set(bones): raise RigError("Every keyframe must explicitly specify every bone")
        pose={}; visibility={}
        for bid,v in k["bones"].items():
            if "visible" in v and (clip["schema_version"]!="1.1" or type(v["visible"])!=bool):raise RigError("Visibility requires schema 1.1 boolean")
            visibility[bid]=v.get("visible",True)
            xy=point(v.get("offset",[0,0])); angle=v.get("angle",0); transform(xy,angle)
            if bones[bid].get("parent") is not None and np.any(xy) and not bones[bid].get("allow_translation",False):
                raise RigError(f"Joint {bid} translation forbidden; preserve bone length")
            if "angle_limits" in bones[bid] and not bones[bid]["angle_limits"][0]<=angle<=bones[bid]["angle_limits"][1]:
                raise RigError(f"Joint {bid} exceeds authored angle limits")
            pose[bid]=[float(xy[0]),float(xy[1]),float(angle)]
        poses.append(pose);visibility_keys.append(visibility)
    if clip["loop"] and (poses[0]!=poses[-1] or visibility_keys[0]!=visibility_keys[-1]): raise RigError("Loop terminal pose must exactly match frame zero; terminal is not exported")
    contacts=clip.get("contacts",[])
    for c in contacts:
        if c["bone"] not in bones: raise RigError("Unknown contact bone")
        point(c["point"]); start=integer(c["start"],0,count-1,"contact start"); stop=integer(c["end"],start,count-1,"contact end")
        for label in ("ground_y","tolerance_px"):
            if not isinstance(c[label],(int,float)) or not math.isfinite(c[label]): raise RigError("Invalid contact target")
        if c["tolerance_px"]<0: raise RigError("Negative contact tolerance")
        if "x_per_frame" in c and (not isinstance(c["x_per_frame"],(int,float)) or not math.isfinite(c["x_per_frame"])): raise RigError("Invalid contact x velocity")
    if clip["action"]=="walking":
        if not clip["loop"] or len({c["bone"] for c in contacts})<2:
            raise RigError("Walking requires a cyclic clip and explicit contacts for both feet")
        if any("x_per_frame" not in c for c in contacts):
            raise RigError("Walking contact requires explicit x_per_frame (root-relative ground velocity)")
        if not all(any(c["start"]<=i<=c["end"] for c in contacts) for i in range(count)):
            raise RigError("Walking requires at least one planted foot at every sample")
    validate_motion(clip.get("motion_quality"),bones,w,h,count)
    return locals()

def matrices(job, frame):
    times,poses,bones=job["times"],job["poses"],job["bones"]
    j=next(i for i,t in enumerate(times[1:]) if frame<=t)
    t=(frame-times[j])/(times[j+1]-times[j])
    world={}
    for bid,b in bones.items():
        a,z=np.array(poses[j][bid]),np.array(poses[j+1][bid])
        v=a+(z-a)*t
        local=transform(point(b["joint"])+v[:2],b.get("rest_angle",0)+v[2])
        parent=b.get("parent")
        world[bid]=(world[parent] if parent else transform(job["origin"]))@local
    return world

def visible_bones(job,frame):
    i=max(i for i,t in enumerate(job["times"]) if t<=frame)
    result={}
    for bid,b in job["bones"].items():result[bid]=job["visibility_keys"][i][bid] and (result[b["parent"]] if b.get("parent") else True)
    return result

def render_frame(job, frame):
    w,h=job["w"],job["h"]; world=matrices(job,frame)
    out=np.zeros((h,w,4),np.uint8); clipped=[];visible=visible_bones(job,frame)
    for p,path,a in sorted(job["parts"],key=lambda v:v[0]["z"]):
        if not visible[p["bone"]]:continue
        if p["id"] in job["meshes"]:
            mesh=job["meshes"][p["id"]]
            attachment=job["bind"][p["bone"]]@transform(-point(p["pivot"]))
            dst=deform_mesh(mesh,job["bind"],world,attachment)
            warped,folded=raster_mesh(a,mesh,dst,w,h)
            if folded:clipped.append(p["id"]+":mesh_fold")
            if dst[:,0].min()<0 or dst[:,0].max()>=w or dst[:,1].min()<0 or dst[:,1].max()>=h:clipped.append(p["id"]+":mesh_bounds")
            mask=warped[:,:,3]>0;out[mask]=warped[mask]
            continue
        m=world[p["bone"]]@transform(-point(p["pivot"]))
        yy,xx=np.where(a[:,:,3]>0); x0,x1=xx.min(),xx.max(); y0,y1=yy.min(),yy.max()
        corners=(m@np.array([[x0,x1,x1,x0],[y0,y0,y1,y1],[1,1,1,1]]))[:2]
        if corners[0].min()<0 or corners[0].max()>=w or corners[1].min()<0 or corners[1].max()>=h:
            clipped.append(p["id"])
        warped=cv2.warpAffine(a,m[:2],(w,h),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=(0,0,0,0))
        mask=warped[:,:,3]>0; out[mask]=warped[mask]
    return out,world,clipped

def render(clip_path, output_root, dry_run=False):
    job=load_job(clip_path); clip,rig=job["clip"],job["rig"]
    w,h,count,cols,fps=[job[k] for k in ("w","h","count","cols","fps")]
    dest=output_root/rig["character"]/clip["id"]/clip["revision"]
    if dest.exists(): raise RigError(f"Revision exists: {dest}")
    if dry_run:
        return {"status":"DRY_RUN","output":str(dest),"frames":count,"fps":fps,"canvas":[w,h],"direction":rig["direction"]}
    frames=[]; worlds=[]; clipping=[]
    for i in range(count):
        a,m,c=render_frame(job,i); frames.append(a); worlds.append(m)
        if c: clipping.append({"frame":i,"parts":c})
    checks=[]
    def check(label,ok,detail): checks.append({"name":label,"status":"PASS" if ok else "FAIL","detail":detail})
    check("canvas_clearance",not clipping,clipping)
    check("nonempty_frames",all(np.any(a[:,:,3]) for a in frames),"Every frame has visible content")
    check("motion",any(not np.array_equal(frames[0],a) for a in frames[1:]),"At least one frame changes")
    check("binary_alpha_and_palette",all(np.isin(a[:,:,3],[0,255]).all() and not np.any(a[a[:,:,3]==0,:3]) and all(tuple(c) in job["palette"] for c in np.unique(a[a[:,:,3]>0,:3],axis=0)) for a in frames),"Exact source swatches; nearest-neighbor transforms")
    if clip["loop"]:
        terminal,_,_=render_frame(job,count)
        check("loop_terminal_exact",np.array_equal(frames[0],terminal),"Virtual terminal equals first frame; excluded from atlas")
        check("loop_no_duplicate_terminal",not np.array_equal(frames[0],frames[-1]),"No duplicate final hold")
    for c in job["contacts"]:
        pts=np.array([(worlds[i][c["bone"]]@np.r_[point(c["point"]),1])[:2] for i in range(c["start"],c["end"]+1)])
        err=float(np.max(np.abs(pts[:,1]-c["ground_y"])))
        xerr=float(np.max(np.abs(np.diff(pts[:,0])-c["x_per_frame"]))) if "x_per_frame" in c and len(pts)>1 else 0.
        check("foot_contact:"+c["bone"],max(err,xerr)<=c["tolerance_px"],{"frames":[c["start"],c["end"]],"max_y_error":err,"max_x_step_error":xerr,"tolerance":c["tolerance_px"]})
    if clip.get("previous_endpoint"):
        prior=load_rgba(resolve(clip_path.parent,clip["previous_endpoint"]))
        check("exact_previous_endpoint",np.array_equal(prior,frames[0]),"Pixel-exact RGBA equality")
    if clip.get("expected_endpoint"):
        prior=load_rgba(resolve(clip_path.parent,clip["expected_endpoint"]))
        check("exact_expected_endpoint",np.array_equal(prior,frames[-1]),"Pixel-exact RGBA equality")
    checks.extend(evaluate_motion(clip.get("motion_quality"),frames,worlds,[visible_bones(job,i) for i in range(count)]))
    dest.mkdir(parents=True,exist_ok=False); sources=dest/"source"; sources.mkdir()
    inputs=[clip_path,job["rig_path"],job["palette_path"],*job["refs"],*[p for _,p,_ in job["parts"]]]
    for key in ("previous_endpoint","expected_endpoint"):
        if clip.get(key): inputs.append(resolve(clip_path.parent,clip[key]))
    provenance=[]
    for i,p in enumerate(dict.fromkeys(inputs)):
        target=sources/f"{i:03d}-{p.name}"; shutil.copy2(p,target)
        provenance.append({"original":str(p),"snapshot":str(target.relative_to(dest)),"sha256":sha(target)})
    rows=math.ceil(count/cols); atlas=np.zeros((rows*h,cols*w,4),np.uint8)
    for i,a in enumerate(frames): atlas[(i//cols)*h:(i//cols+1)*h,(i%cols)*w:(i%cols+1)*w]=a
    rgb=atlas[:,:,:3].copy(); rgb[atlas[:,:,3]==0]=GREEN
    Image.fromarray(atlas).save(dest/"sheet_rgba.png"); Image.fromarray(rgb).save(dest/"sheet_chroma.png")
    Image.fromarray(frames[0]).save(dest/"first_frame_rgba.png"); Image.fromarray(frames[-1]).save(dest/"last_frame_rgba.png")
    # Dark-background diagnostic, with frame numbers and registered ground line.
    sample=sorted(set(round(i*(count-1)/min(11,count-1)) for i in range(min(12,count))))
    thumb=min(192/w,192/h,1.0); tw,th=max(1,round(w*thumb)),max(1,round(h*thumb))
    cc=min(4,len(sample)); contact=Image.new("RGB",(cc*tw,math.ceil(len(sample)/cc)*(th+22)),(45,48,55)); draw=ImageDraw.Draw(contact)
    for j,i in enumerate(sample):
        x,y=(j%cc)*tw,(j//cc)*(th+22)
        im=Image.fromarray(frames[i]).resize((tw,th),Image.Resampling.NEAREST)
        draw.line((x,y+round(job["anchor"][1]*thumb),x+tw-1,y+round(job["anchor"][1]*thumb)),fill=(100,105,115))
        contact.paste(im,(x,y),im); draw.text((x+3,y+th+3),f"Frame {i:02d}",fill=(235,235,235))
    contact.save(dest/"contact_sheet.png")
    imgs=[]
    for a in frames:
        im=a[:,:,:3].copy(); im[a[:,:,3]==0]=GREEN; imgs.append(Image.fromarray(im))
    # GIF delays quantized to centiseconds, with cumulative rounding.
    delays=[10*(round((i+1)*100/fps)-round(i*100/fps)) for i in range(count)]
    imgs[0].save(dest/"preview.gif",save_all=True,append_images=imgs[1:],duration=delays,disposal=2,**({"loop":0} if clip["loop"] else {}))
    if clip.get("motion_quality"):
        scale=clip["motion_quality"].get("display_scale",1); size=(max(1,round(w*scale)),max(1,round(h*scale)))
        small=[]
        for a in frames:
            im=Image.new("RGB",(w,h),(45,48,55)); rgba=Image.fromarray(a); im.paste(rgba,(0,0),rgba);small.append(im.resize(size,Image.Resampling.NEAREST))
        small[0].save(dest/"game_scale_preview.gif",save_all=True,append_images=small[1:],duration=delays,disposal=2,loop=0)
    status="FAIL" if any(c["status"]=="FAIL" for c in checks) else "PASS"
    write(dest/"qc_report.json",{"technical_status":status,"visual_status":"REVIEW_REQUIRED","production_approval":False,"checks":checks,"limitations":"No proof of natural gait, appearance, continuous playback or Godot registration; human review required."})
    write(dest/"manifest.json",{"pipeline":"weighted-rig" if job["meshes"] else "cutout-rig","version":VERSION,"character":rig["character"],"direction":rig["direction"],"action":clip["action"],"id":clip["id"],"revision":clip["revision"],"frame_size":[w,h],"frame_count":count,"fps":fps,"loop":clip["loop"],"columns":cols,"rows":rows,"frame_order":"row-major","anchor":rig["anchor"],"anchor_coordinate_system":"cell top-left, x right, y down","interpolation":"linear translation and rotation; nearest-neighbor rasterization","prop_ownership":rig["prop_ownership"],"palette":str(job["palette_path"]),"input_hashes":provenance,"frame_sha256":[hashlib.sha256(a.tobytes()).hexdigest() for a in frames],"output_hashes":{p.name:sha(p) for p in dest.iterdir() if p.is_file()},"technical_status":status,"production_approval":False})
    return {"status":status,"visual_status":"REVIEW_REQUIRED","output":str(dest),"frames":count}

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("clip",type=Path); p.add_argument("--output-root",type=Path,default=Path.home()/"AIStudio/outputs/rig-animations"); p.add_argument("--dry-run",action="store_true")
    a=p.parse_args()
    try:
        result=render(a.clip.resolve(),a.output_root.resolve(),a.dry_run)
        print(json.dumps(result,indent=2)); return 1 if result["status"]=="FAIL" else 0
    except (RigError,KeyError,TypeError,OSError,ValueError) as e:
        print(f"Rig error: {e}",file=sys.stderr); return 2

if __name__=="__main__": sys.exit(main())
