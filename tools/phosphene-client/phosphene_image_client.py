#!/usr/bin/env python3
"""Reference-conditioned FLUX 3 image jobs through Phosphene's shared queue."""
import argparse
import hashlib
import json
import os
import signal
import sys
import threading
from pathlib import Path
from PIL import Image
from phosphene_client import PhospheneClient, ClientError

PRESET = "flux3_distilled_q4"
ASPECTS = {"1:1s": (512,512), "9:16s": (432,768), "16:9s": (768,432), "2:3": (832,1248)}


def preflight(client, preset, aspect):
    engines = client.json("/image/engine_status")["engines"]
    entry = next((e for e in engines if e["engine"] == preset), None)
    if not entry or not entry.get("fits_mac"):
        raise ClientError(f"FLUX 3 preset {preset} is unavailable on this Mac")
    if not entry.get("cached"):
        raise ClientError(f"FLUX 3 weights are not cached for {preset}; install in Phosphene first")
    if aspect == "2:3" and entry.get("mac_gb_needed", 24) == 24:
        # 24 GB host cannot use full portrait with reference conditioning.
        raise ClientError("Use a small aspect preset for the 24 GB Q4 workflow")
    return entry


def payload_for(reference, prompt, seed, preset, aspect, label):
    return {"mode":"image", "engine_override":preset, "aspect":aspect,
            "n":"1", "seed":str(seed), "prompt":prompt,
            "refs":json.dumps([str(reference.resolve())] if reference else []), "label":label,
            "download_ok":"false"}


def generate(reference, prompt, output, seed, preset=PRESET, aspect="1:1s", client=None):
    client = client or PhospheneClient(timeout=7200,poll_interval=10)
    output = output.resolve()
    sidecar = output.with_suffix(".json")
    checkpoint = output.with_name("phosphene-job.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or sidecar.exists():
        raise ClientError("Refusing to overwrite existing artwork")
    if reference is not None and not reference.is_file():
        raise ClientError("Approved reference image missing")
    if not preset.startswith("flux3_"):
        raise ClientError("Only explicit FLUX 3 presets allowed")
    preflight(client,preset,aspect)
    payload = payload_for(reference,prompt,seed,preset,aspect,output.parent.name)
    # The live engine status has verified the complete cache above. Phosphene's
    # generic repository gate can misreport Base Q4 as missing even at zero bytes.
    payload["download_ok"]="1"
    interrupted=threading.Event()
    old={}
    def handler(sig,frame): interrupted.set()
    for sig in (signal.SIGINT,signal.SIGTERM):
        old[sig]=signal.signal(sig,handler)
    try:
        # Durable receipt prevents repeat generation after an interrupted client.
        if checkpoint.exists():
            receipt=json.loads(checkpoint.read_text())
            if receipt["payload"] != payload:
                raise ClientError("Existing job receipt belongs to different inputs")
            jid=receipt.get("job_id")
            if not jid:
                raise ClientError("Ambiguous prior submission; inspect Phosphene queue")
        else:
            state=client.status()
            if state.get("current") or state.get("queue") or state.get("gpu",{}).get("busy"):
                raise ClientError("Phosphene GPU or queue busy")
            checkpoint.write_text(json.dumps({"payload":payload,"job_id":None},indent=2))
            result=client.json("/queue/add",payload)
            if not result.get("ok") or not result.get("id"):
                raise ClientError(f"Image job rejected: {result}")
            jid=result["id"]
            checkpoint.write_text(json.dumps({"payload":payload,"job_id":jid},indent=2))
        job=client.wait(jid,interrupted)
        if job.get("status")!="done":
            raise ClientError(f"FLUX 3 job {jid}: {job.get('status')} {job.get('error')}")
        params=job.get("params",{})
        if params.get("engine")!="flux3" or params.get("engine_override")!=preset:
            raise ClientError("Unexpected backend; refusing candidate")
        path=Path(job["output_path"])
        provider_meta=json.loads(path.with_suffix(path.suffix+".json").read_text())
        if reference is not None and (provider_meta.get("refs_ignored") or not provider_meta.get("refs")):
            raise ClientError("Reference conditioning was not applied")
        data=client.request("/image?"+__import__("urllib.parse",fromlist=["urlencode"]).urlencode({"path":str(path)}),timeout=120)
        import io
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            if im.format!="PNG" or im.size != ASPECTS[aspect]:
                raise ClientError(f"Unexpected image format or dimensions: {im.format} {im.size}")
        sidecar.write_text(json.dumps({"provider":"Phosphene","preset":preset,"job_id":jid,
            "reference":str(reference.resolve()) if reference else None,"reference_sha256":hashlib.sha256(reference.read_bytes()).hexdigest() if reference else None,
            "prompt":prompt,"seed":seed,"aspect":aspect,"dimensions_px":list(ASPECTS[aspect]),
            "output_sha256":hashlib.sha256(data).hexdigest(),"provider_metadata":provider_meta,
            "production_approval":False},indent=2))
        with output.open("xb") as f:f.write(data)
        return output
    finally:
        for sig,h in old.items():signal.signal(sig,h)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project-id",type=int,help="Use the project art direction saved in Studio")
    p.add_argument("--reference",type=Path)
    p.add_argument("--prompt-file",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--seed",type=int,required=True)
    p.add_argument("--preset",default=PRESET)
    p.add_argument("--aspect",choices=ASPECTS,default="1:1s")
    p.add_argument("--dry-run",action="store_true")
    a=p.parse_args()
    try:
        prompt=a.prompt_file.read_text()
        import os
        direction=json.loads(os.environ.get("AISTUDIO_ART_DIRECTION","null"))
        if a.project_id is not None:
            if direction:raise ValueError("Use either --project-id or inherited art direction")
            from project_art_direction import load
            direction=load(a.project_id)
        if direction:
            prompt += "\n\nProject art direction ("+direction["name"]+" · "+direction["revision"]+"):\n"+direction["description"]
            if a.reference is None and direction.get("reference"):
                a.reference=Path(direction["reference"]["path"])
        if a.dry_run:
            print(json.dumps({"payload":payload_for(a.reference,prompt,a.seed,a.preset,a.aspect,a.output.parent.name),"capability":preflight(PhospheneClient(),a.preset,a.aspect)},indent=2))
        else:
            print(generate(a.reference,prompt,a.output,a.seed,a.preset,a.aspect))
        return 0
    except (OSError,ValueError,ClientError) as e:
        print(f"phosphene-image: {e}",file=sys.stderr);return 2

if __name__=="__main__":raise SystemExit(main())
