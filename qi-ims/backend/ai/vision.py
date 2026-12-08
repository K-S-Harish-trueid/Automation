"""Photo analysis entry point used by the business layer: image check -> detection -> identification -> quality.

Each stage runs through the shared runtime queue. A stage that is switched off or unavailable is reported in
`stages` with its reason; nothing is filled in with simulated output.
"""
from __future__ import annotations

import time

import numpy as np
from PIL import Image

from . import detect, image_check, quality, vlm
from .runtime import ServiceDisabled, runtime


def _load_head():
    from qi.config import settings
    if not settings.freshness_head:
        return None
    import joblib
    return joblib.load(settings.freshness_head)


def analyze_photo(image: Image.Image, products: list[dict], want_quality: bool = True, want_vlm: bool = True) -> dict:
    started = time.perf_counter()
    stages: dict[str, dict] = {}
    check = image_check.check(image, kind="photo")
    result = {"image_check": check, "regions": [], "how": None, "stages": stages}

    # 1. detection
    try:
        dets, t = runtime.run("detector", lambda m: m.detect(image, detect.CONTAINER_WORDS + detect.PRODUCE_WORDS))
        regions, how = detect.regions_from(dets, image.size)
        stages["detect"] = {"ok": True, **t, "raw_boxes": len(dets)}
    except ServiceDisabled as exc:
        regions, how = detect.regions_from([], image.size)
        stages["detect"] = {"ok": False, "error": str(exc)}
    result["how"] = how
    W, H = image.size
    crops = [detect.crop(image, r["box"]) for r in regions]

    # 2. identification and 3. quality (both SigLIP2)
    try:
        head = _load_head() if want_quality else None

        def run(siglip):
            vecs = siglip.embed_images(crops)
            ids = detect.identify(siglip, crops, products, vecs)
            quals = [quality.inspect(siglip, c, i["name"] if i["key"] else "vegetables", head) for c, i in zip(crops, ids)] \
                if want_quality else [None] * len(crops)
            return vecs, ids, quals

        (vecs, ids, quals), t = runtime.run("siglip", run)
        stages["identify"] = {"ok": True, **t}
    except ServiceDisabled as exc:
        vecs, ids, quals = np.zeros((len(crops), 0)), [None] * len(crops), [None] * len(crops)
        stages["identify"] = {"ok": False, "error": str(exc)}

    # 4. optional VLM second opinion on doubtful regions only
    if want_vlm and want_quality:
        for i, q in enumerate(quals):
            if not q or q["status"] in ("good", "image_insufficient"):
                continue
            name = ids[i]["name"] if ids[i] and ids[i]["key"] else "vegetables"
            try:
                text, t = runtime.run("vlm", lambda m: m.ask(crops[i], quality.VLM_PROMPT.format(n=name)))
                quals[i] = quality.merge_vlm(q, vlm.parse_json(text))
                stages.setdefault("vlm", {"ok": True, "runs": 0, "infer_ms": 0.0})
                stages["vlm"]["runs"] += 1
                stages["vlm"]["infer_ms"] += t["infer_ms"]
                stages["vlm"]["device"] = t["device"]
            except ServiceDisabled as exc:
                stages["vlm"] = {"ok": False, "error": str(exc)}
                break
            except Exception as exc:  # noqa: BLE001 - VLM failure must not lose the SigLIP result
                stages["vlm"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                break

    for n, (r, c) in enumerate(zip(regions, crops), start=1):
        x0, y0, x1, y1 = r["box"]
        result["regions"].append({
            "n": n, "box": [x0 / W, y0 / H, (x1 - x0) / W, (y1 - y0) / H], "label": r["label"],
            "det_score": round(r["score"], 3), "identity": ids[n - 1], "quality": quals[n - 1],
            "embedding": [round(float(v), 4) for v in vecs[n - 1]] if len(vecs) and vecs.shape[1] else None,
        })
    result["total_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return result


def similarity(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    va, vb = np.asarray(a), np.asarray(b)
    return float(va @ vb / (np.linalg.norm(va) * np.linalg.norm(vb) + 1e-9))
