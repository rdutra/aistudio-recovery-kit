"""Foreground extraction for flat character art. Masks remain editable by the artist."""
import base64
import io

import cv2
import numpy as np
from PIL import Image, ImageOps

MAX_PIXELS = 16_000_000


def foreground(path, override=None):
    with Image.open(path) as image:
        if image.width * image.height > MAX_PIXELS or min(image.size) < 16:
            raise ValueError("Image must be at least 16 pixels per side and at most 16 megapixels")
        rgba = np.array(ImageOps.exif_transpose(image).convert("RGBA"))
    rgb = rgba[:, :, :3]
    h, w = rgb.shape[:2]
    if override is not None:
        with Image.open(override) as im:
            if im.size != (w, h):
                raise ValueError("Mask size must match the oriented source image")
            mask = np.array(im.convert("L")) >= 128
        method = "artist_mask"
    elif np.any(rgba[:, :, 3] < 128):
        mask = rgba[:, :, 3] >= 128
        method = "alpha"
    else:
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        a = rgb.astype(np.int16)
        green = ((hsv[:, :, 0] >= 32) & (hsv[:, :, 0] <= 95) &
                 (a[:, :, 1] - np.maximum(a[:, :, 0], a[:, :, 2]) > 18) &
                 (hsv[:, :, 1] > 65))
        border = np.concatenate([green[0], green[-1], green[:, 0], green[:, -1]])
        if border.mean() >= .8:
            mask = ~green
            method = "chroma"
        else:
            # GrabCut operates on a bounded working image. The outer frame is
            # background, the inset rectangle is initially probable foreground.
            scale = min(1., 1200 / max(w, h))
            sw, sh = max(16, round(w*scale)), max(16, round(h*scale))
            small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
            mx, my = max(1, round(sw*.025)), max(1, round(sh*.025))
            labels = np.zeros((sh, sw), np.uint8)
            bg, fg = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
            cv2.setRNGSeed(0)
            cv2.grabCut(cv2.cvtColor(small, cv2.COLOR_RGB2BGR), labels,
                        (mx, my, sw-2*mx, sh-2*my), bg, fg, 5, cv2.GC_INIT_WITH_RECT)
            mask = cv2.resize(np.uint8((labels == cv2.GC_FGD) | (labels == cv2.GC_PR_FGD)),
                              (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
            method = "grabcut"
        # Suppress tiny disconnected specks while retaining hands and shoes.
        n, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
        if n > 1:
            largest = int(stats[1:, cv2.CC_STAT_AREA].max())
            keep = stats[:, cv2.CC_STAT_AREA] >= max(8, largest*.002)
            keep[0] = False
            mask = keep[labels]
    ys, xs = np.where(mask)
    if len(xs) < 100:
        raise ValueError("Foreground extraction found too little art. Supply a corrected mask.")
    if mask.mean() > .92:
        raise ValueError("Foreground covers nearly the entire image. Supply a corrected mask.")
    box = [int(xs.min()), int(ys.min()), int(xs.max()+1), int(ys.max()+1)]
    rgba[:, :, 3] = mask.astype(np.uint8)*255
    rgba[~mask] = 0
    return rgba, box, method


def preview(rgba):
    # Lossless grayscale mask, used by the wizard's correction brush.
    im = Image.fromarray(rgba[:, :, 3], "L")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")
