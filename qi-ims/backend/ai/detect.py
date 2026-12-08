"""Crate and product detection (Grounding DINO) + vegetable identification per region (SigLIP2).

A region is normally one crate/box/basket. When no container is found, produce clusters are used, and as a last
resort the whole photo. Boxes are returned as fractions of the image size so the UI can draw them at any scale.
No weights or counts are inferred: a region only suggests *which* product is there.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

from qi.config import settings

from .runtime import Spec, runtime, torch_device
from .siglip import softmax

CONTAINER_WORDS = ["crate", "basket", "box", "sack", "tray"]
PRODUCE_WORDS = ["vegetables", "fruit"]
BOX_THRESHOLD = 0.30
TEXT_THRESHOLD = 0.25


class Detector:
    def __init__(self) -> None:
        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

        self.torch = torch
        self.device = torch_device()
        path = settings.detector_path
        self.processor = AutoProcessor.from_pretrained(path)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(path).to(self.device).eval()
        self.device_name = self.device

    def detect(self, image: Image.Image, words: list[str], box_threshold=BOX_THRESHOLD, text_threshold=TEXT_THRESHOLD):
        torch = self.torch
        text = ". ".join(words) + "."
        inputs = self.processor(images=image, text=text, return_tensors="pt").to(self.device)
        with torch.inference_mode():
            outputs = self.model(**inputs)
        res = self.processor.post_process_grounded_object_detection(
            outputs, inputs["input_ids"], threshold=box_threshold, text_threshold=text_threshold,
            target_sizes=[image.size[::-1]])[0]
        labels = res.get("text_labels") or res.get("labels") or []
        out = []
        for box, score, label in zip(res["boxes"].tolist(), res["scores"].tolist(), labels):
            out.append({"box": [float(v) for v in box], "score": float(score), "label": str(label).strip()})
        return out


def _available() -> str:
    from pathlib import Path
    p = settings.detector_path
    if Path(p).exists():
        return ""
    try:
        from huggingface_hub import try_to_load_from_cache
        hit = try_to_load_from_cache(p, "config.json")
        return "" if isinstance(hit, str) else f"{p} is not downloaded (see docs/MODEL-SETUP.md)"
    except Exception:  # noqa: BLE001
        return f"{p} is not available"


runtime.register(Spec(
    name="detector", title="Crate & product detection (Grounding DINO)", model=settings.detector_path,
    lane="gpu" if torch_device() == "cuda" else "cpu", est_gb=1.0, loader=Detector,
    enabled=lambda: settings.enable_detect, available=_available))


# ---------------------------------------------------------------- geometry helpers

def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def contains(outer, inner, slack=0.85) -> bool:
    ix = max(0.0, min(outer[2], inner[2]) - max(outer[0], inner[0]))
    iy = max(0.0, min(outer[3], inner[3]) - max(outer[1], inner[1]))
    area = (inner[2] - inner[0]) * (inner[3] - inner[1])
    return area > 0 and ix * iy / area >= slack


def nms(dets: list[dict], thr: float = 0.5) -> list[dict]:
    keep: list[dict] = []
    for d in sorted(dets, key=lambda d: -d["score"]):
        if all(iou(d["box"], k["box"]) < thr for k in keep):
            keep.append(d)
    return keep


def regions_from(dets: list[dict], size: tuple[int, int]) -> tuple[list[dict], str]:
    """Pick the regions to inspect. Returns (regions, how)."""
    W, H = size
    area = W * H
    containers = [d for d in dets if any(w in d["label"] for w in CONTAINER_WORDS)]
    produce = [d for d in dets if d not in containers]
    containers = nms(containers, 0.5)
    # drop a box that wraps two or more other containers (a stack or the whole floor), and near-full-frame boxes
    containers = [c for c in containers
                  if sum(contains(c["box"], o["box"]) for o in containers if o is not c) < 2
                  and not ((c["box"][2] - c["box"][0]) * (c["box"][3] - c["box"][1]) > 0.85 * area and len(containers) > 1)]
    # drop tiny boxes (under 0.4% of the photo)
    containers = [c for c in containers if (c["box"][2] - c["box"][0]) * (c["box"][3] - c["box"][1]) > 0.004 * area]
    if containers:
        return containers, "containers"
    produce = [p for p in nms(produce, 0.4) if (p["box"][2] - p["box"][0]) * (p["box"][3] - p["box"][1]) > 0.01 * area]
    if produce:
        return produce, "produce"
    return [{"box": [0.0, 0.0, float(W), float(H)], "score": 0.0, "label": "whole photo"}], "whole"


def crop(image: Image.Image, box, inset: float = 0.06) -> Image.Image:
    """Crop a region, trimming `inset` of each side to cut away most of the crate wall."""
    x0, y0, x1, y1 = box
    dx, dy = (x1 - x0) * inset, (y1 - y0) * inset
    return image.crop((int(max(0, x0 + dx)), int(max(0, y0 + dy)), int(x1 - dx), int(y1 - dy)))


# ---------------------------------------------------------------- identification

UNKNOWN_LABELS = ["an empty crate", "a cardboard box", "a pile of mixed vegetables", "packaged food", "the floor"]
ID_TEMPLATES = ["a photo of a crate of {}.", "a photo of {}."]
ID_MIN_P = 0.55          # top share among all labels
ID_MIN_MARGIN = 0.20     # top share minus second share


def identify(siglip, crops: list[Image.Image], products: list[dict], vecs: np.ndarray | None = None) -> list[dict]:
    """products: [{"key", "name", "plural"}]. Returns per crop {key, name, p, margin, status, top: [...]}."""
    if vecs is None:
        vecs = siglip.embed_images(crops)
    names = [p.get("plural") or p["name"].lower() for p in products]
    texts, owner = [], []
    for i, n in enumerate(names):
        for t in ID_TEMPLATES:
            texts.append(t.format(n))
            owner.append(i)
    for j, u in enumerate(UNKNOWN_LABELS):
        texts.append(f"a photo of {u}.")
        owner.append(len(products) + j)
    logits = siglip.logits(vecs, texts)                         # (n, texts)
    n_labels = len(products) + len(UNKNOWN_LABELS)
    per_label = np.full((len(crops), n_labels), -1e9, dtype=np.float32)
    for col, o in enumerate(owner):
        per_label[:, o] = np.maximum(per_label[:, o], logits[:, col])
    share = softmax(per_label, axis=1)
    out = []
    for r in range(len(crops)):
        order = np.argsort(-share[r])
        top = []
        for k in order[:4]:
            if k < len(products):
                top.append({"key": products[k]["key"], "name": products[k]["name"], "p": round(float(share[r, k]), 3)})
            else:
                top.append({"key": None, "name": UNKNOWN_LABELS[k - len(products)], "p": round(float(share[r, k]), 3)})
        best, second = top[0], top[1] if len(top) > 1 else {"p": 0.0}
        margin = best["p"] - second["p"]
        if best["key"] is None:
            status = "unknown"
        elif best["p"] >= ID_MIN_P and margin >= ID_MIN_MARGIN:
            status = "identified"
        else:
            status = "uncertain"
        out.append({"key": best["key"], "name": best["name"], "p": best["p"], "margin": round(margin, 3),
                    "status": status, "top": [t for t in top if t["key"]][:3]})
    return out
