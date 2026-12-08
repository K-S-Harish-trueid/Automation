"""Deterministic image checks run before any model: resolution, blur, lighting, contrast.

All measurements are made on a copy scaled so its longest side is 640 px, so the blur score does not depend
on camera resolution. Thresholds are in THRESHOLDS and are reported with every result.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

THRESHOLDS = {
    "photo_min_side": 480,      # whole delivery photo
    "crop_min_side": 72,        # a crate/product crop, in original pixels
    "blur_min": 35.0,           # variance of the Laplacian at 640 px; below = too blurry
    "dark_max": 50.0,           # mean grey level; below = too dark
    "bright_min": 225.0,        # mean grey level; above = overexposed
    "contrast_min": 16.0,       # grey standard deviation; below = flat / washed out
    "clipped_max": 0.35,        # share of pixels at 0-5 or 250-255
}


def measure(image: Image.Image) -> dict:
    w, h = image.size
    small = image.copy()
    small.thumbnail((640, 640))
    grey = cv2.cvtColor(np.asarray(small.convert("RGB")), cv2.COLOR_RGB2GRAY)
    return {
        "width": w, "height": h,
        "blur": round(float(cv2.Laplacian(grey, cv2.CV_64F).var()), 1),
        "brightness": round(float(grey.mean()), 1),
        "contrast": round(float(grey.std()), 1),
        "clipped": round(float(((grey <= 5) | (grey >= 250)).mean()), 3),
    }


def check(image: Image.Image, kind: str = "photo") -> dict:
    """kind 'photo' (whole delivery photo) or 'crop' (one region). Returns {ok, issues, metrics, thresholds}."""
    m = measure(image)
    t = THRESHOLDS
    issues = []
    min_side = t["photo_min_side"] if kind == "photo" else t["crop_min_side"]
    if min(m["width"], m["height"]) < min_side:
        issues.append(f"resolution too low ({m['width']}x{m['height']}; need at least {min_side} px on the short side)")
    if m["blur"] < t["blur_min"]:
        issues.append(f"image is blurry (sharpness {m['blur']:.0f}; need {t['blur_min']:.0f})")
    if m["brightness"] < t["dark_max"]:
        issues.append(f"too dark (brightness {m['brightness']:.0f}; need {t['dark_max']:.0f})")
    if m["brightness"] > t["bright_min"]:
        issues.append(f"overexposed (brightness {m['brightness']:.0f})")
    if m["contrast"] < t["contrast_min"]:
        issues.append(f"low contrast ({m['contrast']:.0f})")
    if m["clipped"] > t["clipped_max"]:
        issues.append(f"{m['clipped']:.0%} of pixels are pure black or white")
    return {"ok": not issues, "issues": issues, "metrics": m, "kind": kind}
