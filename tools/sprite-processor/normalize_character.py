#!/usr/bin/env python3
"""Normalize registered character sheets without changing their motion timing."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def child(root, relative):
    path = (root / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(root.resolve()):
        raise ValueError("Path must stay inside the profile folder")
    return path


def palette_mapper(colors):
    if not isinstance(colors, list) or any(not isinstance(c, list) or len(c) != 3
        or any(type(v) != int or not 0 <= v <= 255 for v in c) for c in colors):
        raise ValueError("Invalid RGB palette")
    palette = np.asarray(colors, dtype=np.uint8)
    if palette.ndim != 2 or palette.shape[1] != 3 or not 1 <= len(palette) <= 255:
        raise ValueError("Expected 1–255 RGB palette colors")
    def lab(rgb):
        return cv2.cvtColor(rgb.astype(np.float32).reshape(-1, 1, 3) / 255,
                            cv2.COLOR_RGB2LAB).reshape(-1, 3)
    plab = lab(palette)
    cache = {}
    def apply(frame):
        mask = frame[:, :, 3] > 0
        pixels = frame[mask, :3]
        if not len(pixels):
            return frame
        packed = (pixels[:, 0].astype(np.int32) << 16) | (pixels[:, 1].astype(np.int32) << 8) | pixels[:, 2]
        keys, inverse = np.unique(packed, return_inverse=True)
        missing = [int(k) for k in keys if int(k) not in cache]
        for i in range(0, len(missing), 2048):
            chunk = np.array(missing[i:i+2048], dtype=np.int32)
            rgb = np.stack([(chunk >> 16) & 255, (chunk >> 8) & 255, chunk & 255], axis=1)
            distance = ((lab(rgb.astype(np.uint8))[:, None, :] - plab[None, :, :]) ** 2).sum(axis=2)
            for k, v in zip(chunk, distance.argmin(axis=1)):
                cache[int(k)] = int(v)
        mapped = palette[np.array([cache[int(k)] for k in keys])[inverse]]
        frame[mask, :3] = mapped
        return frame
    return apply


def bounds(frame):
    ys, xs = np.where(frame[:, :, 3] > 0)
    if not len(xs):
        raise ValueError("Empty frame")
    return [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


def transform(frame, config, anchor, size):
    scale = float(config["scale"])
    dx, dy = float(config.get("dx", 0)), float(config.get("dy", 0))
    if not all(math.isfinite(x) for x in (scale, dx, dy)) or not .5 <= scale <= 2 or abs(dx) > size[0] or abs(dy) > size[1]:
        raise ValueError("Invalid scale or offset")
    ax, ay = anchor
    matrix = np.array([[scale, 0, ax * (1-scale) + dx],
                       [0, scale, ay * (1-scale) + dy]], np.float32)
    box = bounds(frame)
    projected = [box[0]*scale+matrix[0, 2], box[1]*scale+matrix[1, 2],
                 box[2]*scale+matrix[0, 2], box[3]*scale+matrix[1, 2]]
    if projected[0] < -1 or projected[1] < -1 or projected[2] > size[0] or projected[3] > size[1]:
        raise ValueError("Transform would crop visible pixels")
    out = cv2.warpAffine(frame, matrix, tuple(size), flags=cv2.INTER_NEAREST,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    out[:, :, 3] = np.where(out[:, :, 3] >= 128, 255, 0)
    out[out[:, :, 3] == 0] = 0
    return out


def run(profile_path, output, root=None):
    root = (root or profile_path.parent).resolve()
    profile = json.loads(profile_path.read_text())
    w, h = profile["cell"]
    cols = profile["columns"]
    anchor = profile["anchor"]
    if not (16 <= w <= 2048 and 16 <= h <= 2048 and 1 <= cols <= 16
            and 0 <= anchor[0] < w and 0 <= anchor[1] < h):
        raise ValueError("Invalid cell, columns or anchor")
    source = child(root, profile["source_root"])
    palette_path = child(root, profile["palette"])
    groups = {}
    for entry in profile["entries"]:
        for endpoint in ("start", "end"):
            group = entry.get(endpoint + "_group")
            if group:
                value = entry[endpoint]
                if group in groups and groups[group] != value:
                    raise ValueError("Linked transforms differ for " + group)
                groups[group] = value
    colors = json.loads(palette_path.read_text())["colors"]
    mapper = palette_mapper(colors)
    output.mkdir(parents=True, exist_ok=False)
    report = {"profile_sha256": sha(profile_path), "palette_sha256": sha(palette_path),
              "cell": [w, h], "anchor": anchor, "entries": [], "warnings": []}
    previews = []
    for entry in profile["entries"]:
        path, count = entry["path"], int(entry["frames"])
        src = child(source, path)
        if not 1 <= count <= 256:
            raise ValueError("Invalid frame count")
        with Image.open(src) as im:
            single = count == 1
            used_cols = 1 if single else cols
            expected = (w * used_cols, h * math.ceil(count / used_cols))
            if im.size != expected:
                raise ValueError(f"{path}: expected {expected}, found {im.size}")
            dst = Image.new("RGBA", expected)
            boxes, samples = [], []
            for i in range(count):
                x, y = i % used_cols * w, i // used_cols * h
                frame = np.array(im.crop((x, y, x+w, y+h)).convert("RGBA"))
                t = i / max(1, count-1)
                t = t*t*(3-2*t)
                a, b = entry["start"], entry.get("end", entry["start"])
                config = {k: float(a.get(k, 0))*(1-t) + float(b.get(k, 0))*t
                          for k in ("scale", "dx", "dy")}
                frame = mapper(transform(frame, config, anchor, (w, h)))
                boxes.append(bounds(frame))
                tile = Image.fromarray(frame)
                dst.paste(tile, (x, y))
                if i in (0, count//2) and (i == 0 or count > 2):
                    samples.append(tile.resize((w//3, h//3), Image.Resampling.NEAREST))
            dest = child(output, path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dst.save(dest)
        widths = [b[2]-b[0]+1 for b in boxes]
        heights = [b[3]-b[1]+1 for b in boxes]
        report["entries"].append({"path": path, "frames": count, "source_sha256": sha(src),
            "output_sha256": sha(dest), "height_range": [min(heights), max(heights)],
            "width_range": [min(widths), max(widths)], "first_bounds": boxes[0]})
        previews.append((path, samples))
    counts = {e["path"]: int(e["frames"]) for e in profile["entries"]}
    def endpoint(spec):
        path, index = spec["path"], int(spec["frame"])
        count = counts[path]
        index = count-1 if index == -1 else index
        if not 0 <= index < count:
            raise ValueError("Invalid handoff frame")
        cols_used = 1 if count == 1 else cols
        x, y = index % cols_used * w, index // cols_used * h
        with Image.open(child(output, path)) as im:
            return np.array(im.crop((x, y, x+w, y+h)).convert("RGBA"))
    for handoff in profile.get("handoffs", []):
        if not np.array_equal(endpoint(handoff[0]), endpoint(handoff[1])):
            raise ValueError("Handoff mismatch between " + handoff[0]["path"] + " and "
                             + handoff[1]["path"] + ". Adjust their linked transforms.")
    report["checked_handoffs"] = len(profile.get("handoffs", []))
    # Contact sheet uses representative frames only. The full sheets remain available.
    sheet = Image.new("RGB", (4*280, max(1, math.ceil(len(previews)/4))*230), "#252a30")
    draw = ImageDraw.Draw(sheet)
    for i, (name, samples) in enumerate(previews):
        x, y = (i % 4)*280, (i // 4)*230
        draw.text((x+4, y+4), name[:43], fill="white")
        for j, tile in enumerate(samples):
            sheet.paste(tile, (x+8+j*125, y+28), tile)
    sheet.save(output / "contact_sheet.png")
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    (output / "profile.json").write_text(json.dumps(profile, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--root", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.profile.resolve(), args.output.resolve(), args.root)))
