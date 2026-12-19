"""Scoped immutable artwork repair for existing rig clips."""
import base64
import binascii
import json
import shutil
import subprocess
import uuid
from pathlib import Path

from animation_editor import roots
from rig_inputs import bundle, fingerprint


def repair(store, project_id, source, digest, part, operation, png=None):
    clip,rig,cp,rp,deps=bundle(source,roots(store,project_id).values())
    if fingerprint(deps)!=digest:
        raise ValueError("Source changed; reload the clip")
    target=next((p for p in rig["parts"] if p["id"]==part),None)
    if not target or part not in ("body","torso"):
        raise ValueError("Select the torso/body layer")
    py=store.root/"tools/sprite-processor/.venv/bin/python"
    tool=store.root/"tools/rig-animation/occlusion_repair.py"
    def run(args):
        result=subprocess.run([str(py),str(tool),*map(str,args)],capture_output=True,text=True,timeout=90)
        if result.returncode:
            raise ValueError((result.stderr or "Occlusion repair failed")[-800:])
        return json.loads(result.stdout)
    if operation=="suggest":
        return run([cp,part])
    if operation=="stress":
        return run([cp,"--stress"])
    if operation!="save" or not png or len(png)>12*1024*1024:
        raise ValueError("Expected a PNG layer")
    try:
        data=base64.b64decode(png,validate=True)
    except (ValueError,binascii.Error):
        raise ValueError("Invalid PNG encoding")
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Expected PNG")
    revision="repair_"+uuid.uuid4().hex[:12]
    folder=store.root/"outputs/rig-editor-clips"/revision
    folder.mkdir(parents=True,exist_ok=False)
    try:
        for p in rig["parts"]:
            old=(rp.parent/p["image"]).resolve()
            p["image"]=str(old)
        layer=folder/"torso.png"
        layer.write_bytes(data)
        original=target["image"]
        target["image"]="torso.png"
        rig["palette"]=str((rp.parent/rig["palette"]).resolve())
        rig["references"]=[str((rp.parent/x).resolve()) for x in rig["references"]]
        clip["rig"]="rig.json";clip["revision"]=revision
        for k in ("previous_endpoint","expected_endpoint"):
            if clip.get(k):clip[k]=str((cp.parent/clip[k]).resolve())
        (folder/"rig.json").write_text(json.dumps(rig,indent=2))
        path=folder/"clip.json";path.write_text(json.dumps(clip,indent=2))
        report=run([path,part,"--validate-layer",original])
        if fingerprint(deps)!=digest:
            raise ValueError("Source changed during repair")
        report["source"]=str(cp);report["part"]=part;report["status"]="REVIEW_REQUIRED"
        (folder/"occlusion-repair.json").write_text(json.dumps(report,indent=2))
        return {"path":str(path),"revision":revision,"report":report}
    except BaseException:
        shutil.rmtree(folder,ignore_errors=True)
        raise
