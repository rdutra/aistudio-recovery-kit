#!/usr/bin/env python3
"""Prepare character keyframes, schedule Phosphene, then process and technically QC the result."""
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
    engine = generation.get("engine", "ltx")
    if engine not in ("ltx", "h3"):
        raise AnimationError("generation.engine must be ltx or h3")
    if engine == "h3":
        if generation.get("mode", "keyframe") != "keyframe":
            raise AnimationError("This orchestrator currently supports H3 in keyframe mode only")
        if not spec.get("end_image"):
            raise AnimationError("H3 keyframe mode requires end_image")
        if generation.get("h3_quality", "draft") not in ("ultra_draft", "fast_draft", "draft", "standard", "high", "best", "fast_hd"):
            raise AnimationError("generation.h3_quality is not a supported Phosphene H3 quality")
        if generation.get("h3_orientation", "landscape") not in ("landscape", "portrait"):
            raise AnimationError("generation.h3_orientation must be landscape or portrait")
        if generation.get("h3_length", "3s") not in ("3s", "5s", "10s", "10s_dense", "15s"):
            raise AnimationError("generation.h3_length is not a supported Phosphene H3 length")
    elif generation.get("mode", "i2v") != "i2v":
        raise AnimationError("The LTX path in this orchestrator supports generation.mode=i2v only")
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
    source_crop=out.get("source_crop")
    if source_crop is not None and (not isinstance(source_crop,dict)
            or any(not isinstance(source_crop.get(k),int) for k in ("x","y","width","height"))
            or source_crop["x"]<0 or source_crop["y"]<0
            or source_crop["width"]<1 or source_crop["height"]<1):
        raise AnimationError("output_requirements.source_crop must have non-negative integer x/y and positive integer width/height")
    if "detect_letterbox" in out and not isinstance(out["detect_letterbox"],bool):
        raise AnimationError("output_requirements.detect_letterbox must be a boolean")
    if "auto_fit_scale" in out and not isinstance(out["auto_fit_scale"],bool):
        raise AnimationError("output_requirements.auto_fit_scale must be a boolean")
    if out.get("detect_letterbox") and source_crop is not None:
        raise AnimationError("Set either output_requirements.source_crop or detect_letterbox=true")
    continuity = out.get("continuity", {})
    if not isinstance(continuity, dict) or set(continuity) - {"auto_register", "lock_endpoint", "blend_frames"}:
        raise AnimationError("Invalid continuity configuration")
    if any(not isinstance(continuity.get(k, False), bool) for k in ("auto_register", "lock_endpoint")) or type(continuity.get("blend_frames", 6)) is not int or not 1 <= continuity.get("blend_frames", 6) <= 24:
        raise AnimationError("Continuity switches must be boolean and blend_frames must be 1..24")
    if continuity and not spec.get("previous_endpoint"):
        raise AnimationError("Continuity requires previous_endpoint")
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


def prepare_keyframe_images(spec: dict, base: Path, size: tuple[int, int]) -> tuple[Image.Image, Image.Image, dict, dict]:
    """Prepare start/end conditions on one green canvas, matching the start's native subject scale."""
    sys.path.insert(0, str(SPRITE_DIR))
    from sprite_processor import matte

    start_path = _resolve(base, spec.get("previous_endpoint") or spec["starting_image"])
    if spec.get("previous_endpoint"):
        declared = _resolve(base, spec["starting_image"])
        if not declared.is_file() or _sha(declared) != _sha(start_path):
            raise AnimationError("For a chained animation, starting_image must be the exact previous_endpoint file or a byte-identical copy")
    end_path = _resolve(base, spec["end_image"])
    for label, path in (("Starting", start_path), ("Ending", end_path)):
        if not path.is_file() or path.stat().st_size == 0:
            raise AnimationError(f"{label} keyframe image is missing or empty: {path}")

    width, height = size
    # Registered cell inputs share one coordinate system. Never normalize the
    # end by its silhouette height: sitting and standing intentionally differ.
    cell=tuple(spec["output_requirements"]["frame_size"])
    with Image.open(start_path) as si, Image.open(end_path) as ei:
        registered=si.size==ei.size==cell and si.mode=="RGBA" and ei.mode=="RGBA"
        if registered:
            sa=si.getchannel("A"); ea=ei.getchannel("A")
            for alpha in (sa,ea):
                if not set(alpha.getdata())<={0,255}:raise AnimationError("Registered keyframes require binary alpha")
            sb,eb=sa.getbbox(),ea.getbbox()
            if not sb or not eb:raise AnimationError("Registered keyframes cannot be empty")
            union=(min(sb[0],eb[0]),min(sb[1],eb[1]),max(sb[2],eb[2]),max(sb[3],eb[3]))
            uw,uh=union[2]-union[0],union[3]-union[1]
            if uw>width-32 or uh>height-32:
                raise AnimationError("Registered keyframe union cannot fit native scale; select a larger H3 preset")
            left=(width-uw)//2;top=height-16-uh
            delta=[left-union[0],top-union[1]]
            anchor=spec["output_requirements"]["anchor"].get("px")
            if anchor is None:raise AnimationError("Registered keyframes require explicit common cell anchor")
            prepared_anchor=[anchor[0]+delta[0],anchor[1]+delta[1]]
            if not (0<=prepared_anchor[0]<width and 0<=prepared_anchor[1]<height):raise AnimationError("Registered anchor outside H3 canvas")
            results=[]
            for image,path in ((si,start_path),(ei,end_path)):
                cut=image.crop(union);canvas=Image.new("RGB",size,GREEN);canvas.paste(cut.convert("RGB"),(left,top),cut.getchannel("A"))
                meta={"source_path":str(path),"source_sha256":_sha(path),"prepared_size_px":list(size),"prepared_pixel_sha256":_pixel_sha(canvas),"source_size_px":list(cell),"shared_union_crop_xyxy":list(union),"shared_cell_to_prepared_offset_px":delta,"prepared_anchor_px":prepared_anchor,"subject_scale":1.0,"anchor":"registered cell","interpolation":"none"}
                results.append((canvas,meta))
            return results[0][0],results[1][0],results[0][1],results[1][1]
    # Keep full character/prop cutouts, preserving the start's pixel scale and
    # using a common lower-center seat/ground registration for both conditions.
    start_canvas = Image.new("RGB", size, GREEN)
    try:
        with Image.open(start_path) as im:
            im.verify()
        with Image.open(start_path) as im:
            rgba = im.convert("RGBA")
    except (OSError, ValueError) as exc:
        raise AnimationError(f"Starting keyframe image is corrupted or unsupported: {exc}") from exc
    if rgba.width > width or rgba.height > height:
        raise AnimationError(f"Start image {rgba.size} exceeds live H3 canvas {size}; refusing to shrink the approved starting pose")
    if rgba.getchannel("A").getextrema() not in ((0, 0), (255, 255), (0, 255)):
        raise AnimationError("Starting keyframe alpha must be binary; refusing to alter partial-alpha endpoint pixels")
    start_rgb = Image.new("RGB", rgba.size, GREEN)
    if rgba.getchannel("A").getextrema() != (255, 255):
        start_rgb.paste(rgba.convert("RGB"), (0, 0), rgba.getchannel("A"))
    else:
        start_rgb = rgba.convert("RGB")
    left = (width - rgba.width) // 2
    bottom = height - 32
    top = bottom - rgba.height
    if top < 0:
        raise AnimationError("Live H3 canvas has insufficient vertical room for the exact starting image and registration margin")
    start_canvas.paste(start_rgb, (left, top))

    try:
        with Image.open(end_path) as im:
            im.verify()
        with Image.open(end_path) as im:
            end_rgba = im.convert("RGBA")
            end_rgb = end_rgba.convert("RGB")
    except (OSError, ValueError) as exc:
        raise AnimationError(f"Ending keyframe image is corrupted or unsupported: {exc}") from exc
    matte_cfg = {"chroma_rgb": [0, 255, 0], "matte": {
        "min_green": 135, "green_excess": 45, "exact_color_distance": 12,
        "min_component_area": 4, "thin_feature_span": 8, "spill_excess": 30, "spill_limit": 12}}
    if end_rgba.getchannel("A").getextrema() != (255, 255):
        if end_rgba.getchannel("A").getextrema() not in ((0, 0), (0, 255)):
            raise AnimationError("Ending keyframe alpha must be binary; use an opaque image or hard alpha")
        end_array = __import__("numpy").asarray(end_rgb).copy()
        alpha = __import__("numpy").asarray(end_rgba.getchannel("A"), dtype="uint8")
    else:
        end_array, alpha = matte(__import__("numpy").asarray(end_rgb), matte_cfg)
    ys, xs = __import__("numpy").where(alpha > 0)
    if not len(xs):
        raise AnimationError("End image chroma key found no foreground; refusing to synthesize an endpoint")
    bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    rgb_crop = Image.fromarray(end_array).crop(bbox)
    alpha_crop = Image.fromarray(alpha).crop(bbox)
    source_subject_size = rgb_crop.size
    if start_path != end_path and _sha(start_path)!=_sha(end_path):
        raise AnimationError("Different H3 endpoint poses must use shared registered RGBA sprite cells; do not resize pose silhouettes independently")
    subject_height = rgba.height  # Legacy identical tight-crop endpoint only.
    subject_width = max(1, round(rgb_crop.width * subject_height / rgb_crop.height))
    if subject_width > width or subject_height > height - 32:
        raise AnimationError("End image cannot fit the live H3 canvas at the starting image's fixed subject scale")
    resample = Image.Resampling.LANCZOS
    rgb_crop = rgb_crop.resize((subject_width, subject_height), resample)
    alpha_crop = alpha_crop.resize((subject_width, subject_height), Image.Resampling.NEAREST)
    end_canvas = Image.new("RGB", size, GREEN)
    end_left = (width - subject_width) // 2
    end_top = bottom - subject_height
    end_canvas.paste(rgb_crop, (end_left, end_top), alpha_crop)
    # Ensure keyed pixels and every unused canvas pixel are the exact key color.
    end_mask = alpha_crop.point(lambda value: 255 if value >= 128 else 0)
    end_canvas.paste(GREEN, (end_left, end_top, end_left + subject_width, end_top + subject_height))
    end_canvas.paste(rgb_crop, (end_left, end_top), end_mask)
    start_meta = {"source_path": str(start_path), "source_sha256": _sha(start_path), "prepared_size_px": list(size),
                  "prepared_pixel_sha256": _pixel_sha(start_canvas), "subject_size_px": list(rgba.size),
                  "subject_offset_px": [left, top], "subject_scale": 1.0, "anchor": "bottom center"}
    end_meta = {"source_path": str(end_path), "source_sha256": _sha(end_path), "source_size_px": list(end_rgb.size),
                "source_foreground_bbox_xyxy": list(bbox), "source_foreground_size_px": list(source_subject_size),
                "prepared_size_px": list(size), "prepared_pixel_sha256": _pixel_sha(end_canvas),
                "prepared_subject_size_px": [subject_width, subject_height], "prepared_subject_offset_px": [end_left, end_top],
                "uniform_subject_scale_to_start_px": subject_height / source_subject_size[1],
                "matte_parameters": matte_cfg["matte"], "interpolation": "lanczos foreground / nearest binary matte",
                "anchor": "bottom center"}
    if _sha(start_path)==_sha(end_path):
        end_canvas=start_canvas.copy()
        end_meta={**start_meta,"source_path":str(end_path),"source_sha256":_sha(end_path),"identical_conditioning_canvas":True}
    return start_canvas, end_canvas, start_meta, end_meta


def build_prompt(spec: dict) -> str:
    camera = spec["camera"]
    direction = spec.get("movement_mode", "in_place")
    action_lines = {
        "idle": "Hold a quiet listening pose and animate only the movement specified in the motion details.",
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
    if spec["generation"].get("engine", "ltx") == "h3":
        lines.append("Use the supplied first image as the exact opening pose and composition, and the supplied last image as the exact intended final pose and composition. Animate only a coherent, natural transition between those two visible states.")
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
        "Maintain the exact illustration style and color treatment of the supplied artwork; do not introduce pixelation, photorealistic texture, or flickering detail.",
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
    lines.append("Silent game-animation reference only. No speech audio, music, sound effects, ambience, or other audible sound. Visual mouth movement is allowed when requested. No text, subtitles, camera shake, or scene transition.")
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
    h3 = raw.get("h3") or {}
    return {"available": True, "idle": not active, "running": raw.get("running"),
            "current_job": (raw.get("current") or {}).get("id"), "queue_count": len(raw.get("queue") or []),
            "gpu_busy": bool((raw.get("gpu") or {}).get("busy")),
            "tier": {k: tier.get(k) for k in ("key", "label", "i2v_max_dim", "allows_q8", "allows_keyframe", "allows_extend", "times")},
            "h3": {"available": h3.get("available"), "installed": h3.get("installed"),
                   "keyframes": h3.get("keyframes"), "modes": h3.get("modes", []),
                   "tiers": [{k:t.get(k) for k in ("key","quality","length","width","height","frames","available","unavailable_reason")}
                             for t in h3.get("tiers", [])]},
            "raw": raw}


def h3_canvas(preset, orientation="landscape"):
    size=(int(preset["width"]),int(preset["height"]))
    return size[::-1] if orientation=="portrait" else size


def shortest_h3_preset(spec, caps, base, min_quality="draft"):
    """Select the shortest sufficient duration and smallest supported native-scale canvas."""
    h3=caps.get("h3") or {}
    if not (h3.get("available") and h3.get("installed") and h3.get("keyframes") and "keyframe" in h3.get("modes",[])):
        raise AnimationError("H3 keyframe capability unavailable")
    quality_order=("draft","standard","high")
    floor=quality_order.index(min_quality)
    duration=float(spec["duration_seconds"])
    lengths={"3s":3,"5s":5,"10s":10,"15s":15}
    for length, seconds in lengths.items():
        if seconds<duration:continue
        for quality in quality_order[floor:]:
            preset=next((t for t in h3.get("tiers",[]) if t.get("available") and t.get("quality")==quality and t.get("length")==length),None)
            if preset is None:continue
            for orientation in ("portrait","landscape"):
                try:prepare_keyframe_images(spec,base,h3_canvas(preset,orientation))
                except AnimationError:continue
                return {"h3_quality":quality,"h3_length":length,"h3_orientation":orientation}
    raise AnimationError("No available H3 preset fits required duration and both exact canonical poses at native scale")

def check_capability(caps: dict, spec: dict, prepared_size: tuple[int, int]) -> None:
    if not caps.get("available"):
        raise AnimationError("Cannot inspect live Phosphene status; refusing GPU submission: " + caps.get("error", "unknown status error"))
    if not caps.get("idle"):
        raise AnimationError("Phosphene or the GPU is busy; refusing to submit or queue an animation")
    if spec["generation"].get("engine", "ltx") == "h3":
        h3 = caps.get("h3") or {}
        if not (h3.get("available") and h3.get("installed")):
            raise AnimationError("Live Phosphene status does not report Hailuo H3 installed and available")
        if not h3.get("keyframes") or "keyframe" not in h3.get("modes", []):
            raise AnimationError("Live H3 runner does not advertise keyframe mode")
        generation = spec["generation"]
        quality, length = generation.get("h3_quality", "draft"), generation.get("h3_length", "3s")
        preset = next((p for p in h3.get("tiers", []) if p.get("quality") == quality and p.get("length") == length), None)
        if not preset:
            raise AnimationError(f"Live H3 status does not advertise {quality}/{length}")
        if not preset.get("available"):
            raise AnimationError(f"Live H3 preset {quality}/{length} is unavailable: {preset.get('unavailable_reason') or 'unavailable'}")
        if tuple(prepared_size) != h3_canvas(preset, generation.get("h3_orientation", "landscape")):
            raise AnimationError(f"Prepared keyframe canvas {prepared_size} must equal the live H3 preset {preset.get('width')}x{preset.get('height')}")
        if not spec.get("end_image"):
            raise AnimationError("H3 keyframe mode requires an end_image")
        return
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
                             scheduler_wait_timeout: float, prepared_end_image: Path | None = None,
                             live_caps: dict | None = None) -> list[str]:
    client = PHOSPHENE_DIR / "phosphene_client.py"
    generation = spec["generation"]
    if generation.get("engine", "ltx") == "h3":
        if prepared_end_image is None:
            raise AnimationError("H3 command requires a prepared end image")
        preset = next((p for p in ((live_caps or {}).get("h3") or {}).get("tiers", [])
                       if p.get("quality") == generation.get("h3_quality", "draft")
                       and p.get("length") == generation.get("h3_length", "3s") and p.get("available")), None)
        if preset is None:
            raise AnimationError("No available live H3 preset to build a keyframe command")
        frames = int(preset["frames"])
        command = [sys.executable, str(SCHEDULER), "--wait-timeout", str(scheduler_wait_timeout), "--",
                   sys.executable, str(client), "--engine", "h3", "--mode", "keyframe",
                   "--start-image", str(prepared_image), "--end-image", str(prepared_end_image),
                   "--h3-quality", generation.get("h3_quality", "draft"), "--h3-length", generation.get("h3_length", "3s"),
                   "--h3-orientation", generation.get("h3_orientation", "landscape"),
                   "--prompt", build_prompt(spec), "--frames", str(frames), "--width", str(prepared_size[0]), "--height", str(prepared_size[1]),
                   "--output-name", spec["id"], "--job-timeout", str(generation.get("job_timeout_seconds", 3600)),
                   "--poll-interval", str(generation.get("poll_interval_seconds", 15))]
    else:
        frames = frame_count_for_duration(float(spec["duration_seconds"]))
        command = [sys.executable, str(SCHEDULER), "--wait-timeout", str(scheduler_wait_timeout), "--",
               sys.executable, str(client), "--engine", "ltx", "--mode", "i2v", "--image", str(prepared_image),
               "--prompt", build_prompt(spec), "--frames", str(frames), "--width", str(prepared_size[0]),
               "--height", str(prepared_size[1]), "--quality", generation.get("quality", "balanced"),
               "--output-name", spec["id"], "--job-timeout", str(spec["generation"].get("job_timeout_seconds", 3600)),
               "--poll-interval", str(generation.get("poll_interval_seconds", 15))]
    command.append("--video-only")
    seed = generation.get("seed")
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
    if out.get("loop_selection"): result["loop_selection"]=out["loop_selection"]
    result["auto_fit_scale"] = out.get("auto_fit_scale", True)
    if previous:
        result["continuity"] = {"auto_register": True, "lock_endpoint": True, "blend_frames": 6, **out.get("continuity", {})}
    if out.get("playback_fps") is not None:
        result["playback_fps"] = float(out["playback_fps"])
    if out.get("source_crop") is not None: result["source_crop"]=out["source_crop"]
    if out.get("detect_letterbox", bool(previous and out.get("source_crop") is None)): result["detect_letterbox"]=True
    if out.get("scale") is not None: result["scale"]=float(out["scale"])
    return result


def registered_processor_config(spec, video, config_path, base, preparation, output_video_stream):
    is_h3=spec["generation"].get("engine","ltx")=="h3"
    sprite_config=_processor_config(spec,video,config_path,base)
    if is_h3 and preparation.get("prepared_anchor_px") is not None:
        anchor=sprite_config["anchor"]
        anchor.pop("source_px",None)
        anchor["source_image_px"]=preparation["prepared_anchor_px"]
        anchor["source_image_size_px"]=preparation["prepared_size_px"]
        sprite_config["scale"]=1.0
        sprite_config["auto_fit_scale"]=False
    if not is_h3 and tuple(preparation.get("source_size_px",[]))==tuple(spec["output_requirements"]["frame_size"]) and spec["output_requirements"].get("scale")==1.0 and not spec["output_requirements"].get("auto_fit_scale",True) and preparation.get("upscale_factor")==1:
        anchor=sprite_config["anchor"]
        xy=anchor.get("px")
        if xy is not None:
            left,top=preparation["placement_px"]
            anchor.pop("source_px",None)
            anchor["source_image_px"]=[xy[0]+left,xy[1]+top]
            anchor["source_image_size_px"]=preparation["prepared_size_px"]
    # LTX may return a portrait delivery raster with fixed black padding.
    # Only infer a crop for an actual prepared-canvas geometry mismatch.
    ref = sprite_config["anchor"].get("source_image_size_px")
    dw, dh = output_video_stream.get("width"), output_video_stream.get("height")
    if not is_h3 and ref and dw and dh and abs((dw/ref[0])/(dh/ref[1])-1)>.005 and not sprite_config.get("source_crop"):
        sprite_config["detect_letterbox"] = True
    return sprite_config


def execute(spec_path: Path, output_root: Path, *, dry_run: bool = False,
            status_provider: Callable[[], dict] | None = None,
            command_runner: Callable[..., Any] = subprocess.run,
            ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe",
            gpu_wait_timeout: float = 3600) -> dict:
    spec, base = load_spec(spec_path)
    caps = live_capabilities(status_provider)
    generation = spec["generation"]
    is_h3 = generation.get("engine", "ltx") == "h3"
    preset = None
    end_prepared = end_preparation = None
    if is_h3:
        preset = next((p for p in (caps.get("h3") or {}).get("tiers", [])
                       if p.get("quality") == generation.get("h3_quality", "draft")
                       and p.get("length") == generation.get("h3_length", "3s")), None)
        if preset:
            prepared, end_prepared, preparation, end_preparation = prepare_keyframe_images(
                spec, base, h3_canvas(preset,generation.get("h3_orientation","landscape")))
        elif dry_run:
            prepared = Image.new("RGB", (640, 384), GREEN)
            preparation = {"source_path": spec.get("starting_image"), "prepared_size_px": list(prepared.size), "live_preset_missing": True}
        else:
            raise AnimationError("Live Phosphene status does not advertise the requested H3 keyframe preset")
    else:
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
    if gpu_wait_timeout < 0 or not math.isfinite(gpu_wait_timeout):
        raise AnimationError("gpu_wait_timeout must be finite and non-negative")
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
    end_prepared_path = target / "source" / "end-prepared.png" if is_h3 else None
    video_dir = target / "source" / "generated-video"
    command = (build_generation_command(spec, prepared_path, prepared.size, gpu_wait_timeout, end_prepared_path, caps)
               if not (is_h3 and end_prepared is None) else [])
    frame_count = int(preset["frames"]) if is_h3 and preset else frame_count_for_duration(float(spec["duration_seconds"]))
    selected_quality = generation.get("h3_quality", "draft") if is_h3 else generation.get("quality", "balanced")
    plan = {"dry_run": dry_run,"live_phosphene":{k:v for k,v in caps.items() if k!="raw"},
            "would_refuse_render":preflight_error is not None,"preflight_error":preflight_error,
            "animation_spec":spec,"starting_image":preparation,"ending_image":end_preparation,"prepared_preview_size_px":list(prepared.size),
            "prompt":build_prompt(spec),"generation":{"engine":"h3" if is_h3 else "ltx","mode":"keyframe" if is_h3 else "i2v",
                "frame_count":frame_count,"fps":24,"actual_clip_duration_seconds":frame_count/24,
                "quality":selected_quality,"length":generation.get("h3_length") if is_h3 else None,"width":prepared.width,"height":prepared.height},
            "generation_command":command,"generation_environment":{"PHOSPHENE_OUTPUT_DIR":str(video_dir)},
            "processing_stages":["validate/copy source image, end image and references","prepare start/end green canvases at one recorded registration",
                "query live tier and idle state","Phosphene H3 keyframe through shared GPU scheduler" if is_h3 else "Phosphene I2V through shared GPU scheduler","FFprobe and source checksum",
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
        if is_h3:
            end_source = _resolve(base, spec["end_image"])
            end_copy = source_dir / f"end-original{end_source.suffix.lower()}"
            shutil.copy2(end_source, end_copy)
            end_prepared_path.parent.mkdir(parents=True, exist_ok=True)
            end_prepared.save(end_prepared_path, format="PNG", optimize=False)
        reference_records=_copy_reference_files(spec,base,source_dir/"references") if spec.get("character_references") or spec.get("previous_endpoint") else []
        original_spec_copy=source_dir/"animation-spec.json"
        shutil.copy2(Path(spec_path).expanduser().resolve(),original_spec_copy)
        video_dir.mkdir(parents=True,exist_ok=True)
        env=os.environ.copy(); env["PHOSPHENE_OUTPUT_DIR"]=str(video_dir); env["PHOSPHENE_JOB_RECEIPT"]=str(source_dir/"phosphene-job-receipt.json")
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
        if any(stream.get("codec_type")!="video" for stream in client_details.get("ffprobe",{}).get("streams",[])):
            raise AnimationError("Game animation export must contain only video streams")
        output_video_stream=next((stream for stream in client_details.get("ffprobe",{}).get("streams",[]) if stream.get("codec_type")=="video"),{})
        sprite_config=registered_processor_config(spec,video,source_dir/"sprite-config.json",base,preparation,output_video_stream)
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
                         "requested_dimensions_px":[prepared.width,prepared.height],
                         "generation_engine":"h3" if is_h3 else "ltx","generation_mode":"keyframe" if is_h3 else "i2v",
                         "audio_policy":"video_only_export","audio_generation_disabled":client_details.get("audio_generation_disabled",False),
                         "returned_video_dimensions_px":[output_video_stream.get("width"),output_video_stream.get("height")],
                         "video_sha256":_sha(video),"client_metadata_path":str(source_dir/"phosphene-client-metadata.json"),
                         "starting_image":{**preparation,"preserved_copy":str(source_copy),"preserved_sha256":_sha(source_copy),
                                           "prepared_path":str(prepared_path),"prepared_sha256":_sha(prepared_path)},
                         "ending_image":({**end_preparation,
                                           "preserved_copy":str(source_dir / f"end-original{_resolve(base,spec['end_image']).suffix.lower()}"),
                                           "preserved_sha256":_sha(source_dir / f"end-original{_resolve(base,spec['end_image']).suffix.lower()}"),
                                           "prepared_path":str(end_prepared_path),"prepared_sha256":_sha(end_prepared_path)} if is_h3 else None),
                         "references":reference_records,"sprite_revision":str(sprites),"qa_report":str(qa_dir/"qa_report.json"),
                         "qa_status":qa_report["overall_status"],"production_approval":qa_report["production_approval"],
                         "completed_at_utc":datetime.now(timezone.utc).isoformat()}
        (target/"generation-manifest.json").write_text(json.dumps(generation_meta,indent=2)+"\n")
        return {"output_revision":str(target),"video":str(video),"sprites":str(sprites),"qa_report":str(qa_dir/"qa_report.json"),
                "qa_status":qa_report["overall_status"],"production_approval":qa_report["production_approval"]}
    except Exception as exc:
        recoverable = (source_dir/"sprite-config.json").is_file() and (source_dir/"phosphene-client-metadata.json").is_file()
        failure={"status":"failed","stage":"post_processing" if recoverable else "generation_or_preparation","recoverable_source":recoverable,"error":f"{type(exc).__name__}: {exc}","failed_at_utc":datetime.now(timezone.utc).isoformat(),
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
