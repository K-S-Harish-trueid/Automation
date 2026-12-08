"""Visible-quality inspection for one crate/product region.

Pipeline (never one whole-crate photo sent to a VLM and believed):
  1. Image check on the crop (resolution, blur, light).            -> "image_insufficient" when it fails
  2. The crop is split into overlapping tiles so a single bad item in a full crate is not averaged away.
  3. SigLIP2 scores every tile against condition prompts (fresh / rotten-mould / damaged-bruised-cracked /
     shrivelled-wilted / discoloured). An optional saved classifier head (QI_FRESHNESS_HEAD) adds a
     fresh-vs-rotten probability per tile.
  4. Tile results are aggregated into: good | damaged | rotten | mixed | uncertain | image_insufficient.
     Flagged tiles are returned as approximate suspicious areas (tile rectangles, not exact outlines).
  5. Optional: Qwen3-VL describes visible defects on suspicious or uncertain crops. Qwen can only *add* doubt
     (move "good" to "uncertain"); it can never clear a flag raised in step 3.
The result only describes what is visible. It never states that produce is firm, internally fresh or safe to eat.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

from . import image_check
from .siglip import softmax

GROUPS = {
    "good": ["a photo of fresh {n}.", "fresh healthy {n} with smooth undamaged skin."],
    "rotten": ["a photo of rotten {n}.", "moldy {n} covered in fuzzy white or grey mold.",
               "decaying {n} with dark wet rotten spots."],
    "damaged": ["bruised {n}.", "cracked or split {n}.", "crushed, damaged {n}."],
    "shrivelled": ["shrivelled, wrinkled {n}.", "wilted, limp {n}."],
    "discoloured": ["discoloured {n} with dark patches."],
}
DEFECT_TEXT = {"rotten": "rot or mould", "damaged": "bruising, cracks or crushing", "shrivelled": "shrivelling or wilting",
               "discoloured": "discolouration"}
TILE_GRID = 3            # 3x3 tiles with 25% overlap, plus the whole crop
TILE_FLAG = 0.50         # a tile is "bad" when the non-good share is at least this
TILE_SURE_GOOD = 0.70    # a tile is clearly good when the good share is at least this
LABELS = {"good": "Good", "damaged": "Damaged", "rotten": "Rotten", "mixed": "Mixed quality",
          "uncertain": "Uncertain", "image_insufficient": "Image insufficient", "not_checked": "Not checked"}


def tiles(image: Image.Image, grid: int = TILE_GRID, overlap: float = 0.25):
    w, h = image.size
    tw, th = w / (grid - (grid - 1) * overlap), h / (grid - (grid - 1) * overlap)
    sx, sy = tw * (1 - overlap), th * (1 - overlap)
    out = []
    for r in range(grid):
        for c in range(grid):
            box = (int(c * sx), int(r * sy), int(min(w, c * sx + tw)), int(min(h, r * sy + th)))
            out.append((box, image.crop(box)))
    return out


def group_shares(siglip, vecs: np.ndarray, name: str) -> np.ndarray:
    """(n, groups) share of each condition group, in GROUPS order."""
    texts, owner = [], []
    for gi, (g, temps) in enumerate(GROUPS.items()):
        for t in temps:
            texts.append(t.format(n=name))
            owner.append(gi)
    logits = siglip.logits(vecs, texts)
    share = softmax(logits, axis=1)
    out = np.zeros((len(vecs), len(GROUPS)), dtype=np.float32)
    for col, gi in enumerate(owner):
        out[:, gi] += share[:, col]
    return out


def inspect(siglip, crop: Image.Image, product_name: str, head=None) -> dict:
    """One region -> quality result (see module doc)."""
    check = image_check.check(crop, kind="crop")
    if not check["ok"]:
        return {"status": "image_insufficient", "label": LABELS["image_insufficient"], "reasons": check["issues"],
                "image_check": check, "tiles": [], "suspicious": [], "defects": [], "method": "image check"}
    name = (product_name or "vegetables").lower()
    parts = tiles(crop) if min(crop.size) >= 3 * image_check.THRESHOLDS["crop_min_side"] else []
    images = [crop] + [p[1] for p in parts]
    vecs = siglip.embed_images(images)
    shares = group_shares(siglip, vecs, name)                     # (1 + tiles, groups)
    keys = list(GROUPS)
    head_p = None
    if head is not None:
        try:
            head_p = head.predict_proba(vecs)[:, 1]               # P(rotten) per image
        except Exception:  # noqa: BLE001
            head_p = None

    W, H = crop.size
    tile_rows, bad_tiles, good_tiles = [], 0, 0
    defect_votes: dict[str, float] = {}
    for i, (box, _) in enumerate(parts, start=1):
        s = shares[i]
        bad = 1.0 - s[0]
        worst = keys[1 + int(np.argmax(s[1:]))]
        if head_p is not None:
            bad = max(bad, float(head_p[i]))
        flagged = bad >= TILE_FLAG
        bad_tiles += flagged
        good_tiles += s[0] >= TILE_SURE_GOOD and not flagged
        if flagged:
            defect_votes[worst] = defect_votes.get(worst, 0) + bad
        tile_rows.append({"box": [box[0] / W, box[1] / H, (box[2] - box[0]) / W, (box[3] - box[1]) / H],
                          "good": round(float(s[0]), 3), "worst": worst, "worst_share": round(float(s[keys.index(worst)]), 3),
                          "flagged": bool(flagged)})
    whole = shares[0]
    whole_bad = 1.0 - whole[0]
    whole_worst = keys[1 + int(np.argmax(whole[1:]))]
    if head_p is not None:
        whole_bad = max(whole_bad, float(head_p[0]))
    n = len(parts)
    reasons = []
    if n == 0:   # crop too small to tile: judge on the whole crop only
        if whole_bad >= 0.7:
            status = "rotten" if whole_worst == "rotten" else "damaged"
        elif whole[0] >= TILE_SURE_GOOD:
            status = "good"
        else:
            status = "uncertain"
        reasons.append("crop too small to inspect in parts; judged on the whole crop")
    else:
        share_bad = bad_tiles / n
        dominant = max(defect_votes, key=defect_votes.get) if defect_votes else whole_worst
        if share_bad >= 0.6:
            status = "rotten" if dominant == "rotten" else "damaged"
            reasons.append(f"{bad_tiles} of {n} areas show signs of {DEFECT_TEXT.get(dominant, dominant)}")
        elif bad_tiles >= 1 and good_tiles >= 1:
            status = "mixed"
            reasons.append(f"{bad_tiles} of {n} areas look affected ({DEFECT_TEXT.get(dominant, dominant)}); "
                           f"{good_tiles} look fine")
        elif bad_tiles >= 1:
            status = "uncertain"
            reasons.append(f"{bad_tiles} of {n} areas may be affected; the rest are not clearly fine")
        elif good_tiles >= max(1, int(0.6 * n)) and whole[0] >= 0.5:
            status = "good"
            reasons.append(f"no visible defects found in {n} areas")
        else:
            status = "uncertain"
            reasons.append("the photo does not give clear evidence either way")
    defects = sorted({DEFECT_TEXT.get(k, k) for k in defect_votes}) if defect_votes else (
        [DEFECT_TEXT.get(whole_worst, whole_worst)] if status in ("rotten", "damaged") else [])
    return {
        "status": status, "label": LABELS[status], "reasons": reasons, "defects": defects,
        "suspicious": [t for t in tile_rows if t["flagged"]], "tiles": tile_rows,
        "whole": {k: round(float(v), 3) for k, v in zip(keys, whole)},
        "image_check": check, "method": "SigLIP2 zero-shot on 3x3 tiles" + (" + freshness head" if head_p is not None else ""),
        "note": "Visible appearance only. A photo cannot show firmness, internal condition or food safety.",
    }


VLM_PROMPT = ("You inspect fresh produce at goods receiving. Look closely at every item in this photo of {n}. "
              "List only defects you can actually see. Answer with only one JSON object: "
              '{{"visible_defects": ["mould" | "rot" | "discolouration" | "bruising" | "cracks" | "damage" | "shrivelling"], '
              '"affected": "none" | "few" | "some" | "most", "photo_clear_enough": true | false, "note": "one short sentence"}}')


def merge_vlm(result: dict, answer: dict | None) -> dict:
    """Qwen can add doubt, never remove it."""
    if not answer:
        return result
    result["vlm"] = answer
    seen = [str(d).lower() for d in answer.get("visible_defects") or [] if isinstance(d, str)]
    if answer.get("photo_clear_enough") is False and result["status"] == "good":
        result["status"], result["label"] = "uncertain", LABELS["uncertain"]
        result["reasons"].append("the vision-language check says the photo is not clear enough")
    if seen and result["status"] == "good":
        result["status"], result["label"] = "uncertain", LABELS["uncertain"]
        result["reasons"].append("the vision-language check reports: " + ", ".join(seen))
    result["defects"] = sorted(set(result.get("defects", [])) | set(seen))
    return result
