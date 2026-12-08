#!/usr/bin/env python3
"""Deterministic video-to-sprite processing. Exports reviewable assets, never artistic repairs."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

VERSION = "1.3.0"


class ProcessingError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def probe_video(path: Path, ffprobe: str = "ffprobe") -> dict:
    cmd = [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_streams", "-show_frames",
           "-show_entries", "stream=codec_name,width,height,r_frame_rate,avg_frame_rate,duration,nb_frames:frame=best_effort_timestamp_time,pkt_pts_time,pkt_duration_time",
           "-of", "json", str(path)]
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)
        data = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise ProcessingError(f"FFprobe failed: {e}") from e
    streams = data.get("streams", [])
    if not streams:
        raise ProcessingError("Source has no readable video stream")
    frames = data.get("frames", [])
    timestamps = []
    for i, frame in enumerate(frames):
        raw = frame.get("best_effort_timestamp_time", frame.get("pkt_pts_time"))
        if raw is None:
            raise ProcessingError(f"Frame {i} has no presentation timestamp")
        timestamps.append(float(raw))
    if not timestamps or any(b <= a for a, b in zip(timestamps, timestamps[1:])):
        raise ProcessingError("Frame timestamps are missing, duplicated, or non-monotonic")
    data["frame_timestamps"] = timestamps
    data["frame_durations"] = [float(f["pkt_duration_time"]) if f.get("pkt_duration_time") not in (None, "N/A") else None for f in frames]
    return data


def extract_frames(path: Path, target: Path, count: int, ffmpeg: str = "ffmpeg") -> list[Path]:
    target.mkdir(parents=True, exist_ok=False)
    pattern = target / "frame-%08d.png"
    cmd = [ffmpeg, "-v", "error", "-i", str(path), "-map", "0:v:0", "-an", "-fps_mode", "passthrough",
           "-start_number", "0", "-frames:v", str(count), "-pix_fmt", "rgb24", "-compression_level", "1", str(pattern)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        detail = getattr(e, "stderr", b"")
        if isinstance(detail, bytes): detail = detail.decode(errors="replace")
        raise ProcessingError(f"FFmpeg lossless extraction failed: {e}; {detail.strip()}") from e
    frames = sorted(target.glob("frame-*.png"))
    if len(frames) != count:
        raise ProcessingError(f"Decoded {len(frames)} frames but FFprobe reported {count}")
    return frames


def sample_indices(timestamps: list[float], fps: float, endpoints: bool = True) -> list[int]:
    if fps <= 0:
        raise ProcessingError("target_fps must be positive")
    start, end = timestamps[0], timestamps[-1]
    targets = np.arange(start, end + 1e-9, 1.0 / fps).tolist()
    ids = {min(range(len(timestamps)), key=lambda i: abs(timestamps[i] - t)) for t in targets}
    if endpoints:
        ids.update((0, len(timestamps) - 1))
    return sorted(ids)


def gif_delays(durations_sec: list[float]) -> list[int]:
    """Quantize continuous durations to GIF centiseconds without cumulative timing drift."""
    result=[]; elapsed=0.0; previous_boundary=0
    for duration in durations_sec:
        elapsed += max(0.0,float(duration))
        boundary = int(round(elapsed*100.0))
        delay = max(10,(boundary-previous_boundary)*10)
        result.append(delay); previous_boundary=boundary
    return result


def indexed_gif_frame(rgb: np.ndarray, palette: list[tuple[int, int, int]]) -> Image.Image:
    """Build a P-mode GIF frame by exact RGB-to-index lookup, without palette re-quantization."""
    unique_palette = list(dict.fromkeys(tuple(map(int, color)) for color in palette))
    palette_codes = np.asarray([(r << 16) | (g << 8) | b for r, g, b in unique_palette], dtype=np.int64)
    order = np.argsort(palette_codes)
    pixel_codes = ((rgb[:, :, 0].astype(np.int64) << 16)
                   | (rgb[:, :, 1].astype(np.int64) << 8)
                   | rgb[:, :, 2].astype(np.int64))
    positions = np.searchsorted(palette_codes[order], pixel_codes)
    safe_positions = np.minimum(positions, len(order) - 1)
    if np.any(palette_codes[order][safe_positions] != pixel_codes):
        raise ProcessingError("GIF frame contains a color absent from its fixed palette")
    indices = order[safe_positions].astype(np.uint8)
    frame = Image.frombytes("P", (indices.shape[1], indices.shape[0]), indices.tobytes())
    padded = unique_palette + [(0, 0, 0)] * (256 - len(unique_palette))
    frame.putpalette([channel for color in padded for channel in color])
    return frame


def resolve_source_geometry(cfg, decoded_size):
    """Anchor coordinates refer to the prepared content canvas, not delivery raster."""
    anchor=cfg["anchor"]; crop=cfg.get("source_crop")
    size=(crop["width"],crop["height"]) if crop else tuple(decoded_size)
    ref=anchor.get("source_image_size_px"); px=anchor.get("source_image_px")
    if ref is None or px is None:
        return {"content_size":list(size),"decoded_size":list(decoded_size),"scale_multiplier":1.0,"source_anchor_px":anchor.get("source_px"),"mode":"decoded_pixels"}
    sx,sy=size[0]/ref[0],size[1]/ref[1]
    if abs(sx/sy-1)>.005:
        raise ProcessingError("Prepared and decoded content aspect ratios differ; specify verified source_crop or explicit decoded coordinates")
    if anchor.get("source_px") is not None:
        expected=[px[0]*sx,px[1]*sy]
        if max(abs(a-b) for a,b in zip(anchor["source_px"],expected))>1:
            raise ProcessingError("Explicit decoded anchor conflicts with prepared anchor mapping")
    return {"content_size":list(size),"decoded_size":list(decoded_size),"prepared_size":ref,
            "scale_multiplier":1/sy,"source_anchor_px":[px[0]*sx,px[1]*sy],"mode":"prepared_canvas"}

def matte(rgb: np.ndarray, cfg: dict) -> tuple[np.ndarray, np.ndarray]:
    green = np.asarray(cfg["chroma_rgb"], dtype=np.int16)
    pixels = rgb.astype(np.int16)
    excess = pixels[:, :, 1] - np.maximum(pixels[:, :, 0], pixels[:, :, 2])
    distance = np.max(np.abs(pixels - green), axis=2)
    bg = (pixels[:, :, 1] >= cfg["matte"]["min_green"]) & (excess >= cfg["matte"]["green_excess"])
    bg |= distance <= cfg["matte"]["exact_color_distance"]
    # Flood only background candidates connected to image boundary: green clothing holes/details survive.
    candidate = bg.astype(np.uint8)
    flood = candidate.copy()
    h, w = candidate.shape
    mask = np.zeros((h + 2, w + 2), np.uint8)
    for x in range(w):
        if candidate[0, x]: cv2.floodFill(flood, mask, (x, 0), 2)
        if candidate[h - 1, x]: cv2.floodFill(flood, mask, (x, h - 1), 2)
    for y in range(h):
        if candidate[y, 0]: cv2.floodFill(flood, mask, (0, y), 2)
        if candidate[y, w - 1]: cv2.floodFill(flood, mask, (w - 1, y), 2)
    alpha = np.where(flood == 2, 0, 255).astype(np.uint8)
    options=cfg["matte"]
    if options.get("method")=="screen_v2":
        # Screen-colored enclosed gaps (e.g. between legs) are background too.
        # Compare to measured border screen, not only ideal pure green.
        border=np.concatenate((pixels[0],pixels[-1],pixels[:,0],pixels[:,-1]))
        valid=(border[:,1]>120)&(border[:,1]-np.maximum(border[:,0],border[:,2])>80)
        screen=np.median(border[valid],axis=0) if valid.any() else green
        close=np.max(np.abs(pixels-screen),axis=2)<=options.get("screen_tolerance",38)
        strong=(pixels[:,:,1]>=options.get("hole_min_green",145))&(excess>=options.get("hole_green_excess",95))
        alpha[close & strong]=0
        # Remove mixed chroma fringe only adjacent to existing background.
        edge=(cv2.dilate((alpha==0).astype(np.uint8),np.ones((3,3),np.uint8))>0)&(alpha>0)
        mixed=edge & (pixels[:,:,1]>=options.get("edge_min_green",90)) & (excess>=options.get("edge_green_excess",65))
        alpha[mixed]=0
    # Conservative cleanup: remove only components that are both tiny and compact.
    n, labels, stats, _ = cv2.connectedComponentsWithStats((alpha > 0).astype(np.uint8), 8)
    for label in range(1, n):
        x, y, cw, ch, area = stats[label]
        if area < cfg["matte"]["min_component_area"] and max(cw, ch) <= cfg["matte"]["thin_feature_span"]:
            alpha[labels == label] = 0
    rgb_out = rgb.copy()
    # Despill only retained pixels strongly green-dominant; constrain G to max(R,B)+limit.
    p = rgb_out.astype(np.int16)
    spill = (alpha > 0) & ((p[:, :, 1] - np.maximum(p[:, :, 0], p[:, :, 2])) > cfg["matte"]["spill_excess"])
    if options.get("method")=="screen_v2":
        # Do not desaturate interior green clothing. Borrow nearby clean edge colors.
        edge=(cv2.dilate((alpha==0).astype(np.uint8),np.ones((5,5),np.uint8))>0)&(alpha>0)
        spill &= edge
        clean=(alpha>0)&~spill
        if spill.any() and clean.any():
            _,labels=cv2.distanceTransformWithLabels((~clean).astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
            lut=np.zeros((int(labels.max())+1,3),np.int16)
            lut[labels[clean]]=p[clean]
            p[spill]=lut[labels[spill]]
            spill[:]=False
    p[:, :, 1][spill] = np.minimum(p[:, :, 1][spill], np.maximum(p[:, :, 0][spill], p[:, :, 2][spill]) + cfg["matte"]["spill_limit"])
    rgb_out = np.clip(p, 0, 255).astype(np.uint8)
    rgb_out[alpha == 0] = 0
    return rgb_out, alpha


def palette_colors(cfg: dict) -> list[tuple[int, int, int]]:
    path = Path(cfg["palette"]["path"]).expanduser()
    if not path.is_absolute():
        path = Path(cfg["_config_dir"]) / path
    try:
        data = json.loads(path.read_text())
        colors = data.get("colors", data.get("swatches"))
        if isinstance(colors, dict): colors = list(colors.values())
        if not colors: raise ValueError("no colors")
        result = [tuple(map(int, c["rgb"] if isinstance(c, dict) else c)) for c in colors]
    except (OSError, ValueError, TypeError, KeyError) as e:
        raise ProcessingError(f"Cannot read fixed RGB palette {path}: {e}") from e
    for c in cfg["palette"].get("accents", []): result.append(tuple(map(int, c)))
    if any(len(c) != 3 or any(v < 0 or v > 255 for v in c) for c in result):
        raise ProcessingError("Palette RGB entries must contain three values in [0,255]")
    return list(dict.fromkeys(result))


def map_palette(rgb: np.ndarray, alpha: np.ndarray, colors: list[tuple[int, int, int]]) -> np.ndarray:
    # Squared 8-bit channel differences can reach 65,025; int16 overflows before summation.
    pal = np.asarray(colors, dtype=np.int32)
    pixels = rgb.astype(np.int32)
    # RGB Euclidean nearest-color matching is deterministic and does not introduce adaptive colors.
    flat = pixels.reshape(-1, 3)
    out = np.zeros_like(flat, dtype=np.uint8)
    visible = alpha.reshape(-1) > 0
    for start in range(0, len(flat), 4096):
        end = min(start + 4096, len(flat))
        ids = np.flatnonzero(visible[start:end]) + start
        if len(ids):
            d = ((flat[ids, None, :] - pal[None, :, :]) ** 2).sum(axis=2)
            out[ids] = pal[d.argmin(axis=1)]
    return out.reshape(rgb.shape)


def anchor_point(anchor: dict, size: tuple[int, int]) -> tuple[int, int]:
    w, h = size
    kind = anchor["type"]
    if kind in ("ground_contact", "ground"):
        return tuple(anchor.get("px") or [w // 2, h - 1])
    if kind in ("pelvis", "seat", "prop"):
        if "px" not in anchor or anchor["px"] is None:
            raise ProcessingError(f"anchor.type={kind} requires px=[x,y]")
        return tuple(anchor["px"])
    raise ProcessingError(f"Unsupported anchor type: {kind}")


def crop_source_frame(image: np.ndarray, crop: dict | None) -> np.ndarray:
    """Apply a declared source-video crop before matte analysis; coordinates are x/y/width/height."""
    if crop is None:
        return image
    x, y, width, height = (int(crop[k]) for k in ("x", "y", "width", "height"))
    image_h, image_w = image.shape[:2]
    if x < 0 or y < 0 or width < 1 or height < 1 or x + width > image_w or y + height > image_h:
        raise ProcessingError(f"source_crop {crop} is outside decoded source frame {image_w}x{image_h}")
    return image[y:y + height, x:x + width]


def detect_letterbox_crop(image: np.ndarray, *, minimum_bar_px: int = 8, near_black: int = 16) -> dict | None:
    """Deterministically remove paired, near-black uniform bars around an active image."""
    h, w = image.shape[:2]

    def uniform_dark(line: np.ndarray) -> bool:
        dark_fraction = np.mean(np.max(line.astype(np.int16), axis=-1) <= near_black)
        return bool(dark_fraction >= 0.995)

    top = 0
    while top < h and uniform_dark(image[top, :, :]):
        top += 1
    bottom = h
    while bottom > top and uniform_dark(image[bottom - 1, :, :]):
        bottom -= 1
    left = 0
    while left < w and uniform_dark(image[:, left, :]):
        left += 1
    right = w
    while right > left and uniform_dark(image[:, right - 1, :]):
        right -= 1

    crop_top = top if top >= minimum_bar_px and h - bottom >= minimum_bar_px else 0
    crop_bottom = bottom if crop_top else h
    crop_left = left if left >= minimum_bar_px and w - right >= minimum_bar_px else 0
    crop_right = right if crop_left else w
    if crop_left == 0 and crop_top == 0:
        return None
    if crop_right - crop_left < 64 or crop_bottom - crop_top < 64:
        return None
    return {"x": crop_left, "y": crop_top, "width": crop_right - crop_left, "height": crop_bottom - crop_top}


def verified_letterbox_crop(paths):
    """Remove only fixed paired dark bars, verified across every decoded frame."""
    first = cv2.imread(str(paths[0]), cv2.IMREAD_COLOR)
    if first is None:
        raise ProcessingError("Could not read first frame for letterbox detection")
    crop = detect_letterbox_crop(first)
    if crop is None:
        return None
    for path in paths:
        frame = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if frame is None or frame.shape != first.shape:
            raise ProcessingError("Unreadable or inconsistent decoded frame")
        if detect_letterbox_crop(frame) != crop:
            raise ProcessingError("Letterbox geometry changes across frames; manual source crop review required")
    return crop


def contact_sheet(frames: list[Image.Image], cols: int, cell: tuple[int, int]) -> Image.Image:
    cw, ch = cell; rows = math.ceil(len(frames) / cols)
    sheet = Image.new("RGB", (cw * cols, ch * rows), (48, 48, 48))
    for i, frame in enumerate(frames):
        x, y = (i % cols) * cw, (i // cols) * ch
        bg = Image.new("RGBA", cell, (48, 48, 48, 255)); bg.alpha_composite(frame)
        sheet.paste(bg.convert("RGB"), (x, y))
        ImageDraw.Draw(sheet).text((x + 2, y + 2), str(i), fill=(255, 255, 0))
    return sheet


def process(config_path: Path, output_root: Path, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe") -> Path:
    config_path = config_path.resolve()
    try: cfg = json.loads(config_path.read_text())
    except (OSError, ValueError) as e: raise ProcessingError(f"Cannot load JSON config: {e}") from e
    cfg["_config_dir"] = str(config_path.parent)
    validate_config(cfg)
    source = (config_path.parent / cfg["source_video"]).resolve() if not Path(cfg["source_video"]).is_absolute() else Path(cfg["source_video"])
    if not source.is_file(): raise ProcessingError(f"Source video not found: {source}")
    target = output_root / cfg["character"] / cfg["id"] / cfg.get("revision", "r001")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.mkdir(exist_ok=False)
    (target / "source").mkdir()
    shutil.copy2(source, target / "source" / source.name)
    shutil.copy2(config_path, target / "source" / "config.json")
    try:
        probe = probe_video(source, ffprobe)
        src_frames = probe["frame_timestamps"]
        with tempfile.TemporaryDirectory(prefix="sprite-frames-") as work:
            paths = extract_frames(source, Path(work) / "frames", len(src_frames), ffmpeg)
            if cfg.get("detect_letterbox") and cfg.get("source_crop") and not cfg.get("letterbox_crop_detected"):
                raise ProcessingError("Set either source_crop or detect_letterbox, not both")
            if cfg.get("detect_letterbox"):
                detected_crop = verified_letterbox_crop(paths)
                if cfg.get("source_crop") and cfg["source_crop"] != detected_crop:
                    raise ProcessingError("Previously detected letterbox does not match source video")
                cfg["source_crop"] = detected_crop
                cfg["letterbox_crop_detected"] = detected_crop is not None
                stored_config = {key:value for key,value in cfg.items() if not key.startswith("_")}
                (target / "source" / "config.json").write_text(json.dumps(stored_config, indent=2) + "\n")
            geometry=resolve_source_geometry(cfg,(int(probe["streams"][0]["width"]),int(probe["streams"][0]["height"])))
            (target / "source" / "config.json").write_text(json.dumps({k:v for k,v in cfg.items() if not k.startswith("_")},indent=2)+"\n")
            sample_fps = float(cfg["target_fps"])
            playback_fps = float(cfg.get("playback_fps", sample_fps))
            if playback_fps <= 0:
                raise ProcessingError("playback_fps must be positive")
            ids = sample_indices(src_frames, sample_fps, cfg.get("keep_source_endpoints", True))
            decoded = []
            bounds = [None, None, None, None]
            for i in ids:
                bgr = cv2.imread(str(paths[i]), cv2.IMREAD_COLOR)
                if bgr is None: raise ProcessingError(f"Could not read extracted frame {i}")
                bgr = crop_source_frame(bgr, cfg.get("source_crop"))
                rgb, alpha = matte(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), cfg)
                ys, xs = np.where(alpha > 0)
                if len(xs):
                    bounds = [min(bounds[0], int(xs.min())) if bounds[0] is not None else int(xs.min()),
                              min(bounds[1], int(ys.min())) if bounds[1] is not None else int(ys.min()),
                              max(bounds[2], int(xs.max()) + 1) if bounds[2] is not None else int(xs.max()) + 1,
                              max(bounds[3], int(ys.max()) + 1) if bounds[3] is not None else int(ys.max()) + 1]
                decoded.append((i, rgb, alpha))
            if bounds[0] is None: raise ProcessingError("Matte removed all pixels in every selected frame")
            margin = int(cfg.get("crop_margin", 0)); x0=max(0,bounds[0]-margin); y0=max(0,bounds[1]-margin)
            source_crop = cfg.get("source_crop")
            source_w = int(source_crop["width"]) if source_crop else int(probe["streams"][0]["width"])
            source_h = int(source_crop["height"]) if source_crop else int(probe["streams"][0]["height"])
            x1=min(source_w,bounds[2]+margin); y1=min(source_h,bounds[3]+margin)
            frame_w, frame_h = map(int, cfg["frame_size"])
            anchor_src = geometry["source_anchor_px"]
            if anchor_src is None: anchor_src = [(x0+x1)//2, y1-1]
            anchor_dst = anchor_point(cfg["anchor"], (frame_w, frame_h))
            requested_scale = float(cfg["scale"])*geometry["scale_multiplier"] if "scale" in cfg else min(frame_w/(x1-x0), frame_h/(y1-y0))
            # One global scale is constrained by the full animation union and
            # registered anchor. This prevents source occupancy changes from
            # clipping a correctly decoded character or prop in the output.
            ax, ay = map(float, anchor_dst); sx, sy = map(float, anchor_src)
            fit_limits = [float("inf")]
            inset = 1.0
            if sx > x0: fit_limits.append((ax-inset)/(sx-x0))
            if x1 > sx: fit_limits.append((frame_w-inset-ax)/(x1-sx))
            if sy > y0: fit_limits.append((ay-inset)/(sy-y0))
            if y1 > sy: fit_limits.append((frame_h-inset-ay)/(y1-sy))
            safe_scale = min(value for value in fit_limits if value > 0)
            scale = min(requested_scale, safe_scale) if cfg.get("auto_fit_scale", False) else requested_scale
            if scale <= 0: raise ProcessingError("Could not derive a positive registered global scale")
            continuity_cfg = cfg.get("continuity", {})
            continuity_report = None
            endpoint = None
            registration = None
            if continuity_cfg.get("auto_register") or continuity_cfg.get("lock_endpoint"):
                from continuity import fit_transform, reconcile
                endpoint_path = (config_path.parent / cfg["previous_endpoint"]).resolve()
                endpoint = np.asarray(Image.open(endpoint_path).convert("RGBA"))
                if endpoint.shape != (frame_h, frame_w, 4): raise ProcessingError("Continuity endpoint dimensions must match sprite cell")
                if continuity_cfg.get("auto_register"):
                    _, rgb0, alpha0 = decoded[0]
                    registration = fit_transform(np.dstack([map_palette(rgb0, alpha0, palette_colors(cfg)), alpha0]), endpoint, anchor_dst)
                    if registration["silhouette_iou"] < .90 or registration["overlap_rgb_mae"] > 25:
                        raise ProcessingError(f"Automatic registration incompatible with previous endpoint: {registration}")
                    scale = registration["scale"]; anchor_src = registration["source_anchor_px"]
                    cfg["scale"] = scale; cfg["anchor"]["source_px"] = anchor_src
                    (target / "source" / "config.json").write_text(json.dumps({k:v for k,v in cfg.items() if not k.startswith("_")}, indent=2) + "\n")
            # A single affine transform preserves scale and places the configured source landmark at a common cell anchor.
            ox = anchor_dst[0] - float(anchor_src[0]) * scale
            oy = anchor_dst[1] - float(anchor_src[1]) * scale
            pal = palette_colors(cfg)
            out_frames=[]; frame_meta=[]; clipping=[]
            for position,(i, rgb, alpha) in enumerate(decoded):
                clean = map_palette(rgb, alpha, pal)
                rgba = np.dstack([clean, alpha])
                mat = np.array([[scale, 0, ox], [0, scale, oy]], dtype=np.float32)
                transformed = cv2.warpAffine(rgba, mat, (frame_w, frame_h), flags=cv2.INTER_NEAREST,
                                             borderMode=cv2.BORDER_CONSTANT, borderValue=(0,0,0,0))
                ys,xs=np.where(alpha>0)
                outside=len(xs)>0 and (xs.min()*scale+ox<0 or xs.max()*scale+ox>frame_w-1 or ys.min()*scale+oy<0 or ys.max()*scale+oy>frame_h-1)
                if outside or np.any(transformed[0,:,3]) or np.any(transformed[-1,:,3]) or np.any(transformed[:,0,3]) or np.any(transformed[:,-1,3]): clipping.append(i)
                im=Image.fromarray(transformed); out_frames.append(im)
                if position+1<len(ids): duration=src_frames[ids[position+1]]-src_frames[i]
                else:
                    source_durations=probe.get("frame_durations",[])
                    duration=source_durations[i] if i<len(source_durations) and source_durations[i] else (src_frames[i]-src_frames[ids[position-1]] if position else 1/float(cfg["target_fps"]))
                frame_meta.append({"source_index":i,"timestamp_sec":src_frames[i],"duration_sec":duration,
                                   "playback_duration_sec":1.0/playback_fps,
                                   "rgba_sha256":hashlib.sha256(im.tobytes()).hexdigest()})
            if endpoint is not None:
                out_frames[0].save(target / "source" / "registered_first_raw.png")
                out_frames[-1].save(target / "source" / "registered_last_raw.png")
                continuity_report = {"registration": registration, "endpoint_sha256": sha256(endpoint_path), "status": "REGISTRATION_ONLY"}
                if continuity_cfg.get("lock_endpoint"):
                    if clipping:
                        continuity_report.update(status="SKIPPED", reason="Raw transformed frames clip; refusing to hide clipping with endpoint lock")
                    else:
                        reconciled, details = reconcile(out_frames, endpoint, pal, map_palette, continuity_cfg.get("blend_frames", 6), cfg["loop"])
                        continuity_report.update(details)
                        for pos, arr in enumerate(reconciled):
                            frame_meta[pos]["raw_rgba_sha256"] = frame_meta[pos]["rgba_sha256"]
                            frame_meta[pos]["rgba_sha256"] = hashlib.sha256(arr.tobytes()).hexdigest()
                        out_frames = [Image.fromarray(a) for a in reconciled]
                (target / "continuity_report.json").write_text(json.dumps(continuity_report, indent=2))
            loop_report=None
            options=cfg.get("loop_selection",{})
            if options:
                from loop_selection import rank_cycles
                candidates=rank_cycles(out_frames,sample_fps,options)
                loop_report={"status":"REVIEW_REQUIRED","sampled_source_indices":ids,"candidates":candidates,"mode":options["mode"],"terminal_excluded":False}
                if options["mode"]=="range":
                    start,end=options["start"],options["end_exclusive"]
                elif options["mode"]=="auto" and candidates and candidates[0]["score"]<=options.get("max_score",1.0):
                    start,end=candidates[0]["start"],candidates[0]["end_exclusive"]
                else:start=end=None
                if start is not None:
                    if not 0<=start<end<len(out_frames) or end-start<3:
                        raise ProcessingError("Loop range must contain at least three samples and a virtual terminal inside sampled source")
                    loop_report.update(selected_range=[start,end],terminal_excluded=True,terminal_source_index=ids[end])
                    out_frames[end].save(target/"source"/"loop_virtual_terminal.png")
                    out_frames=out_frames[start:end];frame_meta=frame_meta[start:end]
                    loop_report["exported_source_indices"]=[f["source_index"] for f in frame_meta]
                (target/"loop_selection.json").write_text(json.dumps(loop_report,indent=2))
            cw,ch=frame_w,frame_h; cols=int(cfg["columns"]); rows=math.ceil(len(out_frames)/cols)
            rgba_sheet=Image.new("RGBA",(cw*cols,ch*rows),(0,0,0,0))
            green_sheet=Image.new("RGB",(cw*cols,ch*rows),(0,255,0))
            for i,im in enumerate(out_frames):
                x,y=(i%cols)*cw,(i//cols)*ch
                rgba_sheet.alpha_composite(im,(x,y)); green_sheet.paste(im.convert("RGB"),(x,y),im.getchannel("A"))
            # Pure-green fill remains in unoccupied cells and transparent pixels.
            for file, image in ((f"{cfg['id']}_rgba.png",rgba_sheet),(f"{cfg['id']}_chroma.png",green_sheet)):
                image.save(target/file, format="PNG", optimize=False)
            out_frames[0].save(target/"first_frame_rgba.png")
            out_frames[-1].save(target/"last_frame_rgba.png")
            last_green=Image.new("RGB",(cw,ch),(0,255,0)); last_green.paste(out_frames[-1].convert("RGB"),(0,0),out_frames[-1].getchannel("A")); last_green.save(target/"last_frame_chroma.png")
            # Compose against chroma green and quantize against an explicit palette that reserves index 0 for green.
            gif_palette = list(dict.fromkeys(([(0,255,0)] + pal[:255])))[:256]
            gif_frames=[]
            for frame in out_frames:
                opaque=Image.new("RGB",(cw,ch),(0,255,0)); opaque.paste(frame.convert("RGB"),(0,0),frame.getchannel("A"))
                gif_frames.append(indexed_gif_frame(np.asarray(opaque),gif_palette))
            durations=gif_delays([x["playback_duration_sec"] for x in frame_meta])
            gif_frames[0].save(target/f"{cfg['id']}_preview.gif",save_all=True,append_images=gif_frames[1:],duration=durations,loop=0 if cfg["loop"] else 1,disposal=2,optimize=False)
            contact_sheet(out_frames,cols,(cw,ch)).save(target/"contact_sheet.png")
            for i,fr in enumerate(out_frames): fr.save(target/f".qc-frame-{i:05d}.png")
            issues=[]
            if clipping: issues.append({"code":"OUTPUT_CLIPPING","severity":"blocker","frames":clipping,"message":"Opaque pixels touch the output canvas boundary."})
            source_edges=[]
            for i,rgb,alpha in decoded:
                if np.any(alpha[0]) or np.any(alpha[-1]) or np.any(alpha[:,0]) or np.any(alpha[:,-1]): source_edges.append(i)
            if source_edges: issues.append({"code":"SOURCE_BOUNDARY_CONTACT","severity":"blocker","frames":source_edges,"message":"Foreground touches a source video edge; clipped content cannot be reconstructed."})
            refs=[]
            for key in ("reference_turnaround","previous_endpoint"):
                value=cfg.get(key)
                if value:
                    p=(config_path.parent/value).resolve()
                    refs.append({"id":key,"path":str(p),"exists":p.is_file(),"sha256":sha256(p) if p.is_file() else None})
                    if not p.is_file(): issues.append({"code":"MISSING_REFERENCE","severity":"blocker","message":f"Missing required {key}: {p}"})
                else:
                    issues.append({"code":"MISSING_REFERENCE","severity":"blocker","message":f"No {key} was supplied; production approval requires explicit reference/continuity review."})
            if continuity_report and continuity_report.get("status") == "SKIPPED": issues.append({"code":"CONTINUITY_REPAIR_SKIPPED","severity":"blocker","message":continuity_report.get("reason", "Incompatible endpoint")})
            if continuity_report and continuity_report.get("status") == "APPLIED": issues.append({"code":"CONTINUITY_RECONCILIATION_REVIEW","severity":"review_blocker","message":"Review reconciled endpoint and adjacent motion; raw endpoint diagnostics are retained."})
            if loop_report and not loop_report["terminal_excluded"] and options["mode"]=="auto": issues.append({"code":"LOOP_SELECTION_UNRESOLVED","severity":"review_blocker","message":"No sufficiently strong candidate; full clip exported for review only."})
            if cfg.get("require_review",True): issues.append({"code":"VISUAL_REVIEW_REQUIRED","severity":"review_blocker","message":"Review the full body, face, limbs, clothing, props, intended motion and loop/transition endpoints. Automation cannot detect missing anatomy or reconstruct clipped content."})
            # QC exact alpha/chroma checks and only machine-verifiable gates.
            rgba_check=np.asarray(rgba_sheet); chroma_check=np.asarray(green_sheet)
            transparent=rgba_check[:,:,3]==0
            if np.any(rgba_check[transparent,:3]!=0): issues.append({"code":"TRANSPARENT_RGB_NONZERO","severity":"fail"})
            if np.any(chroma_check[transparent] != [0,255,0]): issues.append({"code":"CHROMA_NOT_PURE_GREEN","severity":"fail"})
            status="FAIL" if any(i["severity"] in ("fail","blocker") for i in issues) else "REVIEW_REQUIRED" if issues else "PASS"
            file_hashes={p.name:sha256(p) for p in target.iterdir() if p.is_file() and not p.name.startswith(".qc-")}
            manifest={"pipeline_version":VERSION,"generated_at_utc":datetime.now(timezone.utc).isoformat(),"source":{"path":str(source),"sha256":sha256(source),"probe":probe},"config":{k:v for k,v in cfg.items() if not k.startswith("_")},"references":refs,"animation":{"id":cfg["id"],"type":cfg["animation_type"],"fps":playback_fps,"sampling_fps":sample_fps,"frame_count":len(out_frames),"loop":cfg["loop"],"columns":cols,"rows":rows,"cell_size":[cw,ch],"order":"row-major","frames":frame_meta},"transform":{"scale":scale,"requested_scale":requested_scale,"scale_limited_to_fit":scale<requested_scale,"crop_xyxy":[x0,y0,x1,y1],"source_anchor_px":anchor_src,"cell_anchor_px":anchor_dst,"translation_px":[ox,oy],"interpolation":"nearest"},"matte":cfg["matte"],"palette":{"path":cfg["palette"]["path"],"version":cfg["palette"].get("version"),"colors":pal,"accents":cfg["palette"].get("accents",[])},"props":{"mode":cfg.get("prop_mode","character_only")},"qc_status":status,"unresolved_issues":issues,"sha256":file_hashes}
            manifest["source_geometry"]=geometry
            if loop_report is not None: manifest["loop_selection"]=loop_report
            if continuity_report is not None: manifest["continuity"] = continuity_report
            (target/"manifest.json").write_text(json.dumps(manifest,indent=2))
            qc={"status":status,"production_approval":"BLOCKED" if any(i["severity"] in ("blocker","review_blocker") for i in issues) else "NOT_APPROVED","issues":issues,"metrics":{"source_frames":len(src_frames),"sampled_frames":len(ids),"frame_count":len(out_frames),"source_boundary_contact_frames":source_edges,"output_boundary_contact_frames":clipping,"foreground_palette_colors":len(pal)}}
            (target/"qc_report.json").write_text(json.dumps(qc,indent=2))
            for p in target.glob(".qc-frame-*.png"): p.unlink()
        return target
    except Exception:
        # Keep diagnostics/artifacts if processing has begun; output is an immutable failed revision.
        raise


def validate_config(c: dict) -> None:
    required=("id","character","source_video","animation_type","target_fps","frame_size","columns","loop","palette","chroma_rgb","anchor")
    missing=[k for k in required if k not in c]
    if missing: raise ProcessingError("Missing config fields: " + ", ".join(missing))
    if c.get("schema_version") != "1.0": raise ProcessingError("schema_version must be '1.0'")
    if c["animation_type"] not in ("loop","transition","composite"): raise ProcessingError("animation_type must be loop, transition, or composite")
    if c["animation_type"]=="loop" and not c["loop"]: raise ProcessingError("loop animation_type requires loop=true")
    if c["animation_type"]=="transition" and c["loop"]: raise ProcessingError("transition animation_type requires loop=false")
    if "auto_fit_scale" in c and not isinstance(c["auto_fit_scale"], bool): raise ProcessingError("auto_fit_scale must be a boolean")
    if len(c["frame_size"])!=2 or min(map(int,c["frame_size"]))<1: raise ProcessingError("frame_size must be [width,height]")
    if len(c["chroma_rgb"])!=3 or list(c["chroma_rgb"]) != [0,255,0]: raise ProcessingError("This production spec reserves exact #00FF00 chroma")
    c.setdefault("matte",{})
    if c.get("source_crop") is not None:
        crop=c["source_crop"]
        if not isinstance(crop,dict) or any(not isinstance(crop.get(k),int) for k in ("x","y","width","height")):
            raise ProcessingError("source_crop must contain integer x, y, width, and height")
        if crop["x"]<0 or crop["y"]<0 or crop["width"]<1 or crop["height"]<1:
            raise ProcessingError("source_crop coordinates must be non-negative with positive width and height")
    if "detect_letterbox" in c and not isinstance(c["detect_letterbox"],bool):
        raise ProcessingError("detect_letterbox must be a boolean")
    if c.get("detect_letterbox") and c.get("source_crop") and not c.get("letterbox_crop_detected"):
        raise ProcessingError("Set either source_crop or detect_letterbox, not both")
    if "source_image_px" in c.get("anchor",{}) or "source_image_size_px" in c.get("anchor",{}):
        anchor=c["anchor"]
        px=anchor.get("source_image_px"); size=anchor.get("source_image_size_px")
        if not isinstance(px,list) or len(px)!=2 or any(not isinstance(v,int) or v<0 for v in px):
            raise ProcessingError("anchor.source_image_px must be two non-negative integers")
        if not isinstance(size,list) or len(size)!=2 or any(not isinstance(v,int) or v<1 for v in size):
            raise ProcessingError("anchor.source_image_size_px must be two positive integers")
    options=c.get("loop_selection",{})
    if options:
        if not c["loop"] or c.get("previous_endpoint"):raise ProcessingError("Loop extraction requires a standalone loop without a chained endpoint")
        if options.get("mode") not in ("rank","auto","range"):raise ProcessingError("Invalid loop selection mode")
        if options["mode"]=="range" and any(type(options.get(k)) is not int for k in ("start","end_exclusive")):raise ProcessingError("Loop range requires integer sample indices")
        if not 0<options.get("min_seconds",.8)<=options.get("max_seconds",1.6):raise ProcessingError("Invalid loop period bounds")
    continuity = c.get("continuity", {})
    if not isinstance(continuity, dict) or set(continuity) - {"auto_register", "lock_endpoint", "blend_frames"}: raise ProcessingError("Invalid continuity configuration")
    if any(not isinstance(continuity.get(k, False), bool) for k in ("auto_register", "lock_endpoint")): raise ProcessingError("Continuity switches must be booleans")
    if type(continuity.get("blend_frames", 6)) is not int or not 1 <= continuity.get("blend_frames", 6) <= 24: raise ProcessingError("continuity.blend_frames must be 1..24")
    if (continuity.get("auto_register") or continuity.get("lock_endpoint")) and not c.get("previous_endpoint"): raise ProcessingError("Continuity requires previous_endpoint")
    c["matte"].setdefault("method","screen_v2")
    for key,value in {"min_green":135,"green_excess":45,"exact_color_distance":8,"min_component_area":4,"thin_feature_span":8,"spill_excess":30,"spill_limit":12}.items(): c["matte"].setdefault(key,value)


def main(argv=None) -> int:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path,nargs="?",help="Versioned JSON animation configuration")
    p.add_argument("--output-root",type=Path,default=Path("outputs/sprites"))
    p.add_argument("--ffmpeg",default="ffmpeg"); p.add_argument("--ffprobe",default="ffprobe")
    p.add_argument("--dry-run",action="store_true",help="Validate config and source metadata without writing outputs")
    p.add_argument("--qa",type=Path,help="Run read-only QA on an existing asset revision directory")
    p.add_argument("--qa-output",type=Path,help="New diagnostics output directory (must not already exist)")
    args=p.parse_args(argv)
    try:
        if args.qa:
            from quality_assurance import run_qa
            result=run_qa(args.qa,args.qa_output,args.ffmpeg,args.ffprobe)
            report=json.loads((result/"qa_report.json").read_text())
            print(f"{result}\nstatus={report['overall_status']}")
            return 1 if report["overall_status"]=="FAIL" else 0
        if args.config is None: p.error("config is required unless --qa is used")
        if args.dry_run:
            cfg=json.loads(args.config.read_text()); validate_config(cfg)
            source=Path(cfg["source_video"]); source=source if source.is_absolute() else args.config.resolve().parent/source
            print(json.dumps({"config_valid":True,"source_exists":source.is_file(),"output_root":str(args.output_root)},indent=2)); return 0
        result=process(args.config,args.output_root,args.ffmpeg,args.ffprobe)
        print(result); return 0
    except (RuntimeError,OSError) as e:
        print(f"sprite-processor: {e}",file=sys.stderr); return 2


if __name__=="__main__": raise SystemExit(main())
