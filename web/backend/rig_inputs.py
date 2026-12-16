"""Scoped deterministic rig input bundles for queue admission and mappings."""
import hashlib,json
from pathlib import Path

def bundle(value,roots):
    roots=[Path(r).resolve() for r in roots]
    paths=[]
    def checked(value,base,suffix,limit):
        p=(base/Path(value).expanduser()).resolve(strict=True)
        if not p.is_file() or p.suffix.lower() not in suffix or not any(p.is_relative_to(r) for r in roots) or p.stat().st_size>limit:
            raise ValueError("Rig input outside allowed scope or size limit")
        if p not in paths:paths.append(p)
        if len(paths)>62:raise ValueError("Too many rig dependencies")
        return p
    def doc(value,base):
        p=checked(value,base,{".json"},1024**2)
        d=json.loads(p.read_text())
        if not isinstance(d,dict) or d.get("schema_version") not in ("1.0","1.1"):raise ValueError("Unknown rig/clip schema")
        return d,p
    clip,cp=doc(value,Path.home());rig,rp=doc(clip["rig"],cp.parent)
    image={".png"}
    for part in rig["parts"]:checked(part["image"],rp.parent,image,50*1024**2)
    for ref in rig["references"]:checked(ref,rp.parent,image,50*1024**2)
    checked(rig["palette"],rp.parent,{".json"},1024**2)
    for k in ("previous_endpoint","expected_endpoint"):
        if clip.get(k):checked(clip[k],cp.parent,image,50*1024**2)
    return clip,rig,cp,rp,paths

def fingerprint(paths):
    return hashlib.sha256(json.dumps([(str(p),hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths],sort_keys=True).encode()).hexdigest()


def require_continuous_limbs(rig):
    """Reject split anatomical joint chains at new queue admission; legacy reads remain valid."""
    parts=rig.get("parts",[])
    rigid={p.get("bone") for p in parts if not p.get("mesh")}
    bones={b["id"]:b for b in rig.get("bones",[])}
    import re
    for child in rigid:
        if not child or not re.search(r"(?:forearm|shin|elbow|knee|wrist|ankle|hand|foot)$",child,re.I):continue
        parent=bones.get(child,{}).get("parent")
        if parent in rigid and re.search(r"(?:upperarm|forearm|thigh|shin|shoulder|elbow|hip|knee|wrist|ankle)$",parent,re.I):
            raise ValueError("Legacy split limb: continuous weighted mesh required across "+parent+" / "+child)
