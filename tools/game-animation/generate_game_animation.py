#!/usr/bin/env python3
"""Prepare a character start image, schedule Phosphene I2V, then process and QC the result."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
PHOSPHENE_DIR = ROOT / "tools" / "phosphene-client"
SCHEDULER = ROOT / "tools" / "gpu-job-scheduler" / "gpu_job_scheduler.py"
SPRITE_DIR = ROOT / "tools" / "sprite-processor"
ACTION_NAMES = {
    "idle", "walking", "running", "seated_typing", "talking_gesturing", "turning",
    "sitting_down", "standing_up", "object_interaction", "transition", "composite",
}
GREEN = (0, 255, 0)
SCHEMA_VERSION = "1.0"


class AnimationError(RuntimeError):
    pass


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _pixel_sha(image: Image.Image) -> str:
    return hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest()


def _safe(value: str, field: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value):
        raise AnimationError(f"{field} must use 1-80 letters, digits, underscores, or hyphens")
    return value


def load_spec(path: Path) -> tuple[dict, Path]:
    path = path.expanduser().resolve()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise AnimationError(f"Cannot read animation specification: {exc}") from exc
    validate_spec(data)
    return data, path.parent


def _resolve(base: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def validate_spec(spec: dict) -> None:
    required = ("schema_version", "id", "character", "starting_image", "starting_pose", "orientation",
                "action", "camera", "palette", "duration_seconds", "loop_behavior", "prop_ownership",
                "intended_endpoint", "generation", "output_requirements", "preparation")
    missing = [key for key in required if key not in spec]
    if missing:
        raise AnimationError("Missing specification fields: " + ", ".join(missing))
    if spec["schema_version"] != SCHEMA_VERSION:
        raise AnimationError(f"schema_version must be {SCHEMA_VERSION}")
    _safe(str(spec["id"]), "id"); _safe(str(spec["character"]), "character")
    _safe(str(spec.get("revision", "r001")), "revision")
    if spec["action"] not in ACTION_NAMES:
        raise AnimationError(f"action must be one of {', '.join(sorted(ACTION_NAMES))}")
    if spec["loop_behavior"] not in ("loop", "one_shot"):
        raise AnimationError("loop_behavior must be loop or one_shot")
    if spec["loop_behavior"] == "loop" and spec["action"] in {"sitting_down", "standing_up", "transition"}:
        raise AnimationError(f"{spec['action']} is a one-time transition and cannot use loop_behavior=loop")
    duration = float(spec["duration_seconds"])
    if not math.isfinite(duration) or duration <= 0 or duration > 30:
        raise AnimationError("duration_seconds must be finite and between 0 and 30")
    camera = spec["camera"]
    if not isinstance(camera, dict) or camera.get("locked", True) is not True:
        raise AnimationError("Game character clips require camera.locked=true")
    if camera.get("movement", "none") not in ("none", "locked"):
        raise AnimationError("Camera movement is unsupported for registered character animations")
    prep = spec["preparation"]
    factor = prep.get("upscale_factor", 1)
    if not isinstance(factor, int) or factor < 1 or factor > 8:
        raise AnimationError("preparation.upscale_factor must be an integer from 1 to 8")
    padding = prep.get("padding_px", {})
    if any(not isinstance(padding.get(side, 0), int) or padding.get(side, 0) < 0 for side in ("top", "right", "bottom", "left")):
        raise AnimationError("preparation.padding_px values must be non-negative integers")
    generation = spec["generation"]
    quality = generation.get("quality", "balanced")
    if quality not in ("quick", "balanced", "standard", "high"):
        raise AnimationError("generation.quality must be quick, balanced, standard, or high")
    out = spec["output_requirements"]
    frame_size = out.get("frame_size")
    if not isinstance(frame_size, list) or len(frame_size) != 2 or any(not isinstance(v, int) or v < 1 for v in frame_size):
        raise AnimationError("output_requirements.frame_size must be positive [width,height]")
    if not isinstance(out.get("columns"), int) or out["columns"] < 1:
        raise AnimationError("output_requirements.columns must be a positive integer")
    if float(out.get("target_fps", 0)) <= 0:
        raise AnimationError("output_requirements.target_fps must be positive")
    palette = spec["palette"]
    if not isinstance(palette, dict) or not palette.get("path"):
        raise AnimationError("palette.path is required")
    if out.get("prop_mode", "character_only") not in ("character_only", "character_and_chair", "character_and_prop", "composite"):
        raise AnimationError("output_requirements.prop_mode is invalid")
    if out.get("handoff") and not spec.get("previous_endpoint") and not out["handoff"].get("previous_endpoint"):
        raise AnimationError("output_requirements.handoff requires a previous approved endpoint path")
    if out.get("handoff") and not spec.get("previous_endpoint"):
        raise AnimationError("Exact chained handoffs require previous_endpoint and starting_image to be the same approved image")
    if not isinstance(spec.get("character_references", []), list):
        raise AnimationError("character_references must be an array")
    for reference in spec.get("character_references", []):
        if not isinstance(reference, dict) or not reference.get("path"):
            raise AnimationError("Each character reference needs path, role, and optional notes")


def frame_count_for_duration(duration: float) -> int:
    # Match the existing Phosphene client's 24 fps, 8n+1 frame-count policy.
    return max(9, round(duration * 24 / 8) * 8 + 1)


def prepare_start_image(spec: dict, base: Path) -> tuple[Image.Image, dict]:
    start_value = spec.get("previous_endpoint") or spec["starting_image"]
    start = _resolve(base, start_value)
    if spec.get("previous_endpoint"):
        declared = _resolve(base, spec["starting_image"])
        if not declared.is_file() or _sha(declared) != _sha(start):
            raise AnimationError("For a chained animation, starting_image must be the exact previous_endpoint file or a byte-identical copy")
    if not start.is_file() or start.stat().st_size == 0:
        raise AnimationError(f"Starting image is missing or empty: {start}")
    try:
        with Image.open(start) as source:
            source.verify()
        with Image.open(start) as source:
            if source.width < 1 or source.height < 1:
                raise AnimationError("Starting image has invalid dimensions")
            original_mode = source.mode
            rgba = source.convert("RGBA")
            original_size = [rgba.width, rgba.height]
            source_pixel_hash = _pixel_sha(rgba)
    except (OSError, ValueError) as exc:
        raise AnimationError(f"Starting image is corrupted or unsupported: {exc}") from exc
    pixels = rgba.load()
    transparent = 0
    for y in range(rgba.height):
        for x in range(rgba.width):
            r, g, b, a = pixels[x, y]
            if a not in (0, 255):
                raise AnimationError("Starting image alpha must be binary (0 or 255); refusing to alter endpoint pixels")
            if a == 0:
                pixels[x, y] = (*GREEN, 255)
                transparent += 1
    if transparent == 0:
        # Opaque starts must already use exact green in their corner background; no implicit segmentation.
        corners = [rgba.getpixel(point)[:3] for point in ((0, 0), (rgba.width-1, 0), (0, rgba.height-1), (rgba.width-1, rgba.height-1))]
        if any(tuple(corner) != GREEN for corner in corners):
            raise AnimationError("Opaque starting images must already have pure-green corner background or real transparency")
    factor = spec["preparation"].get("upscale_factor", 1)
    if factor > 1:
        rgba = rgba.resize((rgba.width * factor, rgba.height * factor), Image.Resampling.NEAREST)
    padding = spec["preparation"].get("padding_px", {})
    left, top = int(padding.get("left", 0)), int(padding.get("top", 0))
    right, bottom = int(padding.get("right", 0)), int(padding.get("bottom", 0))
    canvas = Image.new("RGBA", (rgba.width + left + right, rgba.height + top + bottom), (*GREEN, 255))
    canvas.alpha_composite(rgba, (left, top))
    prepared = canvas.convert("RGB")
    return prepared, {"source_path": str(start), "source_sha256": _sha(start), "source_pixel_sha256": source_pixel_hash,
                      "source_size_px": original_size, "source_mode": original_mode,
                      "prepared_size_px": list(prepared.size), "prepared_pixel_sha256": _pixel_sha(prepared),
                      "upscale_factor": factor, "interpolation": "nearest" if factor > 1 else "none",
                      "padding_px": {"left": left, "top": top, "right": right, "bottom": bottom},
                      "placement_px": [left, top], "transparent_source_pixels_composited_to_green": transparent}


def build_prompt(spec: dict) -> str:
    camera = spec["camera"]
    direction = spec.get("movement_mode", "in_place")
    action_lines = {
        "idle": "Perform a subtle living idle: breathing, small posture settling, and restrained secondary motion.",
        "walking": "Perform a complete natural walking cycle with alternating steps, weight transfer, and coordinated arm swing.",
        "running": "Perform a complete running cycle with clear stride phases, weight transfer, and coordinated arm swing.",
        "seated_typing": "Remain seated and type with small alternating hand and forearm movements; keep chair and lower body still unless specified.",
        "talking_gesturing": "Talk silently with natural small mouth, head, and hand gestures; do not add text or subtitles.",
        "turning": "Turn the whole character naturally from the specified starting orientation to the stated endpoint orientation.",
        "sitting_down": "Lower the character into the chair with coherent balance and contact; keep the chair placement stable unless it is an intended moving prop.",
        "standing_up": "Rise from the seated pose with coherent balance and contact; preserve the intended chair ownership and endpoint.",
        "object_interaction": "Reach for, contact, manipulate, and release the specified object with clear hand-object contact.",
        "transition": "Perform the single one-time transition described by the start pose and intended endpoint.",
        "composite": "Animate the character and owned prop together while preserving their contact, occlusion, and relative registration.",
    }
    lines = [
        "Create a 2D game character animation from the supplied starting image.",
        f"Character: {spec['character']}. Starting pose: {spec['starting_pose']}. Orientation: {spec['orientation']}.",
        f"View: {camera.get('view', 'match the starting image')}; framing: {camera.get('framing', 'preserve the starting framing')}; perspective: fixed and stable.",
        "Camera is completely locked: no pan, tilt, zoom, roll, reframing, cuts, or perspective change.",
        action_lines[spec["action"]],
    ]
    if spec["action"] in ("walking", "running") and direction != "travel":
        lines.append("Animate the gait in place; keep the character's root position and camera framing fixed while feet cycle naturally.")
    if direction == "travel":
        lines.append("The character intentionally travels through the fixed frame as specified; do not move the camera.")
    prop = spec["prop_ownership"]
    lines.extend([
        f"Prop ownership and handling: {prop}. Preserve the specified ownership and contact; add no unrequested props.",
        f"Intended endpoint: {spec['intended_endpoint']}.",
        "Preserve the character's anatomy, identity, face, hairstyle, glasses, clothing, colors, silhouette, and source scale from the starting image and named character references.",
        "Keep limb count and anatomy coherent. Do not crop, hide, invent, morph, or reconstruct body parts or props; leave enough clearance around the full character.",
        f"Use a uniform pure chroma-green background RGB #00FF00. No shadows, gradients, reflections, green spill, floor line, or other background content.",
        "Maintain pixel-art cluster character and color treatment from the supplied image; do not add photorealistic texture or flickering detail.",
    ])
    if spec["loop_behavior"] == "loop":
        lines.append("This is intended as a loop: begin and end at a compatible motion phase with continuous pose and velocity. Do not insert a held duplicate at the seam.")
    else:
        lines.append("This is a one-time non-looping transition. Preserve both the specified starting pose and intended endpoint; do not force a cycle.")
    if spec.get("motion_notes"):
        lines.append("Motion details: " + str(spec["motion_notes"]))
    if spec["palette"].get("description"):
        lines.append("Approved palette guidance: " + str(spec["palette"]["description"]))
    else:
        lines.append("Palette version: " + str(spec["palette"].get("version", "approved project palette")) + "; retain the supplied image's actual colors and accents.")
    for reference in spec.get("character_references", []):
        if reference.get("notes"):
            lines.append(f"Reference ({reference.get('role', 'character')}): {reference['notes']}")
    lines.append("No dialogue audio, soundtrack, text, subtitles, camera shake, or scene transition.")
    return "\n\n".join(lines)


def _load_phosphene():
    if str(PHOSPHENE_DIR) not in sys.path:
        sys.path.insert(0, str(PHOSPHENE_DIR))
    import phosphene_client
    return phosphene_client


def live_capabilities(status_provider: Callable[[], dict] | None = None) -> dict:
    try:
        raw = status_provider() if status_provider else _load_phosphene().PhospheneClient(timeout=5).status()
    except Exception as exc:
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"}
    tier = raw.get("tier") or {}
    active = bool(raw.get("current") or raw.get("queue") or (raw.get("gpu") or {}).get("busy"))
    return {"available": True, "idle": not active, "running": raw.get("running"),
            "current_job": (raw.get("current") or {}).get("id"), "queue_count": len(raw.get("queue") or []),
            "gpu_busy": bool((raw.get("gpu") or {}).get("busy")),
            "tier": {k: tier.get(k) for k in ("key", "label", "i2v_max_dim", "allows_q8", "allows_keyframe", "allows_extend", "times")},
            "raw": raw}


def check_capability(caps: dict, spec: dict, prepared_size: tuple[int, int]) -> None:
    if not caps.get("available"):
        raise AnimationError("Cannot inspect live Phosphene status; refusing GPU submission: " + caps.get("error", "unknown status error"))
    if not caps.get("idle"):
        raise AnimationError("Phosphene or the GPU is busy; refusing to submit or queue an animation")
    tier = caps.get("tier") or {}
    max_dim = int(tier.get("i2v_max_dim") or 0)
    if max_dim <= 0:
        raise AnimationError("Live Phosphene tier does not advertise image-to-video support")
    width, height = prepared_size
    if max(width, height) > max_dim:
        raise AnimationError(f"Prepared image is {width}x{height}; live I2V max side is {max_dim}")
    if width % 32 or height % 32:
        raise AnimationError(f"Prepared image dimensions {width}x{height} must both be divisible by 32")
    quality = spec["generation"].get("quality", "balanced")
    times = tier.get("times") or {}
    if quality == "high" and times.get("high") is None:
        raise AnimationError("Live tier does not advertise high-quality rendering")
    local = _load_phosphene().parser()
    action = next((a for a in local._actions if a.dest == "quality"), None)
    if action and quality not in action.choices:
        raise AnimationError(f"Installed Phosphene client does not support quality={quality}")


def build_generation_command(spec: dict, prepared_image: Path, prepared_size: tuple[int,int],
                             scheduler_wait_timeout: float) -> list[str]:
    frames = frame_count_for_duration(float(spec["duration_seconds"]))
    client = PHOSPHENE_DIR / "phosphene_client.py"
    command = [sys.executable, str(SCHEDULER), "--wait-timeout", str(scheduler_wait_timeout), "--",
               sys.executable, str(client), "--mode", "i2v", "--image", str(prepared_image),
               "--prompt", build_prompt(spec), "--frames", str(frames), "--width", str(prepared_size[0]),
               "--height", str(prepared_size[1]), "--quality", spec["generation"].get("quality", "balanced"),
               "--output-name", spec["id"], "--job-timeout", str(spec["generation"].get("job_timeout_seconds", 3600)),
               "--poll-interval", str(spec["generation"].get("poll_interval_seconds", 15))]
    seed = spec["generation"].get("seed")
    if seed is not None:
        command += ["--seed", str(int(seed))]
    return command


def _copy_reference_files(spec: dict, base: Path, destination: Path) -> list[dict]:
    destination.mkdir(parents=True,exist_ok=True)
    records=[]
    refs = list(spec.get("character_references", []))
    if spec.get("previous_endpoint"):
        refs.append({"path": spec["previous_endpoint"], "role": "previous_endpoint"})
    for index, ref in enumerate(refs):
        path = _resolve(base, ref["path"])
        if not path.is_file():
            raise AnimationError(f"Character reference not found: {path}")
        target = destination / f"{index:02d}-{_safe(str(ref.get('role','reference')).replace(' ','-'),'reference role')}{path.suffix.lower()}"
        shutil.copy2(path, target)
        records.append({"role": ref.get("role", "reference"), "source_path": str(path), "stored_path": str(target),
                        "sha256": _sha(path), "stored_sha256": _sha(target), "notes": ref.get("notes")})
    return records


def _processor_config(spec: dict, video: Path, config_path: Path, base: Path) -> dict:
    out = spec["output_requirements"]
    palette_path = _resolve(base, spec["palette"]["path"])
    if not palette_path.is_file():
        raise AnimationError(f"Approved palette not found: {palette_path}")
    turnaround = next((ref for ref in spec.get("character_references", []) if ref.get("role") == "turnaround"), None)
    turnaround_path = str(_resolve(base, turnaround["path"])) if turnaround else None
    previous = _resolve(base, spec["previous_endpoint"]) if spec.get("previous_endpoint") else None
    loop = spec["loop_behavior"] == "loop"
    prop_mode=out.get("prop_mode","character_only")
    animation_type = "composite" if spec["action"] == "composite" or prop_mode in ("character_and_chair","character_and_prop","composite") else "loop" if loop else "transition"
    qa = dict(out.get("qa", {}))
    handoff = out.get("handoff", {})
    if previous:
        qa["handoff"] = {"previous_endpoint": str(previous), "offset_xy": handoff.get("offset_xy", [0, 0]),
                         "exclude_regions": handoff.get("exclude_regions", []), "allowed_different_pixels": 0}
    result={"schema_version":"1.0","id":spec["id"],"character":spec["character"],"revision":spec.get("revision","r001"),
            "source_video":str(video),"reference_turnaround":turnaround_path,"previous_endpoint":str(previous) if previous else None,
            "transition_link":spec.get("transition_link"),"animation_type":animation_type,"target_fps":out["target_fps"],
            "frame_size":out["frame_size"],"columns":out["columns"],"loop":loop,"keep_source_endpoints":True,
            "crop_margin":out.get("crop_margin",4),
            "palette":{"path":str(palette_path),"version":spec["palette"].get("version"),"accents":spec["palette"].get("accents",[])},
            "chroma_rgb":[0,255,0],"matte":out.get("matte",{}),"anchor":out["anchor"],
            "prop_mode":prop_mode,"require_review":True,"qa":qa}
    if out.get("scale") is not None: result["scale"]=float(out["scale"])
    return result


def execute(spec_path: Path, output_root: Path, *, dry_run: bool = False,
            status_provider: Callable[[], dict] | None = None,
            command_runner: Callable[..., Any] = subprocess.run,
            ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe",
            gpu_wait_timeout: float = 3600) -> dict:
    spec, base = load_spec(spec_path)
    prepared, preparation = prepare_start_image(spec, base)
    palette_path=_resolve(base,spec["palette"]["path"])
    if not palette_path.is_file(): raise AnimationError(f"Approved palette not found: {palette_path}")
    sys.path.insert(0,str(SPRITE_DIR))
    from sprite_processor import palette_colors
    try:
        palette_colors({"palette":{"path":str(palette_path),"accents":spec["palette"].get("accents",[])},"_config_dir":str(base)})
    except Exception as exc:
        raise AnimationError(f"Palette validation failed before rendering: {exc}") from exc
    for reference in spec.get("character_references",[]):
        path=_resolve(base,reference["path"])
        if not path.is_file(): raise AnimationError(f"Character reference not found: {path}")
    if spec.get("previous_endpoint") and not _resolve(base,spec["previous_endpoint"]).is_file():
        raise AnimationError(f"Previous approved endpoint not found: {_resolve(base,spec['previous_endpoint'])}")
    generation = spec["generation"]
    if gpu_wait_timeout < 0 or not math.isfinite(gpu_wait_timeout):
        raise AnimationError("gpu_wait_timeout must be finite and non-negative")
    caps = live_capabilities(status_provider)
    preflight_error=None
    try: check_capability(caps, spec, prepared.size)
    except AnimationError as exc: preflight_error=str(exc)
    if not dry_run and preflight_error:
        raise AnimationError(preflight_error)
    revision = spec.get("revision", "r001")
    target = output_root.expanduser().resolve() / spec["character"] / spec["id"] / revision
    if target.exists() and not dry_run:
        raise AnimationError(f"Output revision already exists; refusing to overwrite: {target}")
    prepared_path = target / "source" / "start-prepared.png"
    video_dir = target / "source" / "generated-video"
    command = build_generation_command(spec, prepared_path, prepared.size, gpu_wait_timeout)
    plan = {"dry_run": dry_run,"live_phosphene":{k:v for k,v in caps.items() if k!="raw"},
            "would_refuse_render":preflight_error is not None,"preflight_error":preflight_error,
            "animation_spec":spec,"starting_image":preparation,"prepared_preview_size_px":list(prepared.size),
            "prompt":build_prompt(spec),"generation":{"frame_count":frame_count_for_duration(float(spec["duration_seconds"])),"fps":24,
                "actual_clip_duration_seconds":frame_count_for_duration(float(spec["duration_seconds"]))/24,
                "quality":generation.get("quality","balanced"),"width":prepared.width,"height":prepared.height},
            "generation_command":command,"generation_environment":{"PHOSPHENE_OUTPUT_DIR":str(video_dir)},
            "processing_stages":["validate/copy source image and references","prepare green canvas with integer nearest-neighbor upscale",
                "query live tier and idle state","Phosphene I2V through shared GPU scheduler","FFprobe and source checksum",
                "sprite processor export","technical QC and diagnostic pack"],"output_revision":str(target)}
    if dry_run:
        return plan
    target.mkdir(parents=True, exist_ok=False)
    source_dir=target/"source"; source_dir.mkdir()
    try:
        spec_source=_resolve(base,spec.get("previous_endpoint") or spec["starting_image"])
        source_copy=source_dir/ f"start-original{spec_source.suffix.lower()}"
        shutil.copy2(spec_source,source_copy)
        prepared_path.parent.mkdir(parents=True,exist_ok=True)
        prepared.save(prepared_path,format="PNG",optimize=False)
        reference_records=_copy_reference_files(spec,base,source_dir/"references") if spec.get("character_references") or spec.get("previous_endpoint") else []
        original_spec_copy=source_dir/"animation-spec.json"
        shutil.copy2(Path(spec_path).expanduser().resolve(),original_spec_copy)
        video_dir.mkdir(parents=True,exist_ok=True)
        env=os.environ.copy(); env["PHOSPHENE_OUTPUT_DIR"]=str(video_dir)
        # Re-check via the existing client inside its own preflight as well; scheduler protects GPU jobs.
        live_again=live_capabilities(status_provider)
        check_capability(live_again,spec,prepared.size)
        completed=command_runner(command,cwd=str(ROOT),env=env,capture_output=True,text=True,check=False)
        stdout=getattr(completed,"stdout","") or ""; stderr=getattr(completed,"stderr","") or ""
        if completed.returncode:
            raise AnimationError(f"Scheduled Phosphene client failed ({completed.returncode}): {stderr[-4000:] or stdout[-4000:]}")
        video_match=re.search(r"^video=(.+)$",stdout,re.MULTILINE)
        meta_match=re.search(r"^metadata=(.+)$",stdout,re.MULTILINE)
        if not video_match or not meta_match:
            raise AnimationError("Phosphene client completed without reporting video and metadata paths")
        video=Path(video_match.group(1).strip()); client_metadata=Path(meta_match.group(1).strip())
        if not video.is_file() or not client_metadata.is_file():
            raise AnimationError("Phosphene client reported missing video or generation metadata")
        shutil.copy2(client_metadata,source_dir/"phosphene-client-metadata.json")
        client_details=json.loads(client_metadata.read_text())
        output_video_stream=next((stream for stream in client_details.get("ffprobe",{}).get("streams",[]) if stream.get("codec_type")=="video"),{})
        sprite_config=_processor_config(spec,video,source_dir/"sprite-config.json",base)
        sprite_config_path=source_dir/"sprite-config.json"
        sprite_config_path.write_text(json.dumps(sprite_config,indent=2)+"\n")
        sys.path.insert(0,str(SPRITE_DIR))
        from sprite_processor import process as process_sprite_video
        from quality_assurance import run_qa
        sprites=process_sprite_video(sprite_config_path,target/"sprites",ffmpeg,ffprobe)
        qa_dir=run_qa(sprites,ffmpeg=ffmpeg,ffprobe=ffprobe)
        qa_report=json.loads((qa_dir/"qa_report.json").read_text())
        generation_meta={"status":"complete","prompt":plan["prompt"],"live_capabilities":{k:v for k,v in live_again.items() if k!="raw"},
                         "scheduler_command":command,"client_stdout":stdout,"client_stderr":stderr,"video_path":str(video),
                         "requested_i2v_dimensions_px":[prepared.width,prepared.height],
                         "returned_video_dimensions_px":[output_video_stream.get("width"),output_video_stream.get("height")],
                         "video_sha256":_sha(video),"client_metadata_path":str(source_dir/"phosphene-client-metadata.json"),
                         "starting_image":{**preparation,"preserved_copy":str(source_copy),"preserved_sha256":_sha(source_copy),
                                           "prepared_path":str(prepared_path),"prepared_sha256":_sha(prepared_path)},
                         "references":reference_records,"sprite_revision":str(sprites),"qa_report":str(qa_dir/"qa_report.json"),
                         "qa_status":qa_report["overall_status"],"production_approval":qa_report["production_approval"],
                         "completed_at_utc":datetime.now(timezone.utc).isoformat()}
        (target/"generation-manifest.json").write_text(json.dumps(generation_meta,indent=2)+"\n")
        return {"output_revision":str(target),"video":str(video),"sprites":str(sprites),"qa_report":str(qa_dir/"qa_report.json"),
                "qa_status":qa_report["overall_status"],"production_approval":qa_report["production_approval"]}
    except Exception as exc:
        failure={"status":"failed","error":f"{type(exc).__name__}: {exc}","failed_at_utc":datetime.now(timezone.utc).isoformat(),
                 "starting_image":preparation,"prepared_image":str(prepared_path),"generation_command":command,
                 "preserved_revision":str(target)}
        (source_dir/"generation-failure.json").write_text(json.dumps(failure,indent=2)+"\n")
        raise


def main(argv: list[str] | None = None) -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec",type=Path)
    parser.add_argument("--output-root",type=Path,default=ROOT/"outputs"/"animations")
    parser.add_argument("--dry-run",action="store_true",help="Print prompt, live status, command, and stages; do not reserve output or submit a job")
    parser.add_argument("--gpu-wait-timeout",type=float,default=3600)
    parser.add_argument("--ffmpeg",default="ffmpeg"); parser.add_argument("--ffprobe",default="ffprobe")
    args=parser.parse_args(argv)
    try:
        result=execute(args.spec,args.output_root,dry_run=args.dry_run,ffmpeg=args.ffmpeg,ffprobe=args.ffprobe,gpu_wait_timeout=args.gpu_wait_timeout)
        print(json.dumps(result,indent=2,ensure_ascii=False))
        if not args.dry_run and result.get("qa_status") in ("FAIL","REVIEW_REQUIRED"):
            return 1
        return 0
    except (AnimationError,OSError,ValueError) as exc:
        print(f"game-animation: {exc}",file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
