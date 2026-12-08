"""Nuqta OCR worker process. Runs inside the Nuqta environment (torch-XPU on this laptop, CUDA elsewhere).

Protocol (one JSON object per line):
  stdout first line: {"ready": true, "device": "...", "load_s": 12.3}  or {"ready": false, "error": "..."}
  stdin:  {"id": 1, "image": "C:/path/page.jpg", "mode": "markdown", "max_new_tokens": 2048}
  stdout: {"id": 1, "text": "...", "seconds": 14.2, "looped": false, "accel_mb": 2100.5}
The parent ends the process to free all model memory.
"""
from __future__ import annotations

import argparse
import json
import sys
import time


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--device", default="xpu")
    ap.add_argument("--dtype", default="float16")
    a = ap.parse_args()
    out = sys.stdout
    sys.stdout = sys.stderr          # library prints must not corrupt the protocol
    try:
        import torch
        from nuqta import OCR

        started = time.perf_counter()
        ocr = OCR(a.model, backend="transformers", dtype=a.dtype, device_map=a.device)
        load_s = time.perf_counter() - started
    except Exception as exc:  # noqa: BLE001
        out.write(json.dumps({"ready": False, "error": f"{type(exc).__name__}: {exc}"}) + "\n")
        out.flush()
        return

    def accel_mb():
        try:
            if a.device == "xpu" and torch.xpu.is_available():
                return torch.xpu.memory_allocated() / 2**20
            if a.device == "cuda" and torch.cuda.is_available():
                return torch.cuda.memory_allocated() / 2**20
        except Exception:  # noqa: BLE001
            return None
        return None

    out.write(json.dumps({"ready": True, "device": a.device, "load_s": round(load_s, 2), "accel_mb": accel_mb()}) + "\n")
    out.flush()
    for line in sys.stdin:
        if not line.strip():
            continue
        req = {}
        try:
            req = json.loads(line)
            started = time.perf_counter()
            result = ocr.read(req["image"], mode=req.get("mode", "markdown"),
                              max_new_tokens=int(req.get("max_new_tokens", 2048)))
            pages = getattr(result, "pages", [])
            reply = {"id": req.get("id"), "text": result.text, "seconds": round(time.perf_counter() - started, 2),
                     "looped": any(getattr(p, "looped", False) for p in pages), "accel_mb": accel_mb()}
        except Exception as exc:  # noqa: BLE001
            reply = {"id": req.get("id"), "error": f"{type(exc).__name__}: {exc}"}
        out.write(json.dumps(reply, ensure_ascii=False) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
