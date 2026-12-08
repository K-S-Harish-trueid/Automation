"""Receipt reading: Nuqta OCR (mandatory reader) + rule-based structuring.

Nuqta reads the page in its "markdown" mode (tables as Markdown/HTML), which scored best on Arabic receipts in our
benchmarks (IMS_ec2 / AraReceipt: 89.5% of quantity/price numbers vs 49% for Qwen3-VL-2B). The text is then
structured by rules (receipt_parse.py, ported from IMS_ec2): no language model decides the numbers.
"""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps

from qi.config import settings

from . import receipt_parse
from .runtime import Spec, runtime

MARKDOWN_PROMPT = ("Convert this document to Markdown: headings, paragraphs, lists and tables in reading order. "
                   "Include only the diacritics visible in the image.")


def nuqta_path() -> str:
    return settings.resolve_model(settings.nuqta_path, "Nuqta-Arabic-OCR-0.8B")


# ---------------------------------------------------------------- backends

class _Worker:
    """Nuqta in its own process (keeps the main server free of torch-XPU and frees all memory on unload)."""

    def __init__(self) -> None:
        script = Path(__file__).with_name("nuqta_worker.py")
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            [settings.nuqta_python, "-u", str(script), "--model", nuqta_path(), "--device", settings.nuqta_device,
             "--dtype", settings.nuqta_dtype],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            creationflags=flags)
        self.lock = threading.Lock()
        self.n = 0
        self._accel = None
        hello = self._readline(timeout=600)
        if not hello.get("ready"):
            self.close()
            raise RuntimeError("Nuqta worker failed to start: " + str(hello.get("error", "no reply")))
        self.device_name = f"{hello.get('device')} (Nuqta worker)"
        self.worker_load_s = hello.get("load_s")
        self._accel = hello.get("accel_mb")

    def _readline(self, timeout: float) -> dict:
        box: dict = {}

        def read():
            box["line"] = self.proc.stdout.readline()

        t = threading.Thread(target=read, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            self.close()
            raise TimeoutError(f"Nuqta did not answer within {timeout:.0f} s")
        line = box.get("line") or ""
        if not line:
            raise RuntimeError("Nuqta worker stopped unexpectedly")
        return json.loads(line)

    def read(self, image: Image.Image) -> dict:
        with self.lock, tempfile.TemporaryDirectory(prefix="qi-nuqta-") as tmp:
            path = Path(tmp) / "page.png"
            image.save(path)
            self.n += 1
            self.proc.stdin.write(json.dumps({"id": self.n, "image": str(path), "mode": "markdown",
                                              "max_new_tokens": 2048}) + "\n")
            self.proc.stdin.flush()
            reply = self._readline(timeout=settings.nuqta_timeout_s)
        if "error" in reply:
            raise RuntimeError(reply["error"])
        self._accel = reply.get("accel_mb")
        return {"text": reply["text"], "model_seconds": reply.get("seconds"), "looped": reply.get("looped", False)}

    def accel_mb(self):
        return self._accel

    def close(self) -> None:
        try:
            if self.proc.poll() is None:
                self.proc.stdin.close()
                self.proc.terminate()
                self.proc.wait(timeout=20)
        except Exception:  # noqa: BLE001
            try:
                self.proc.kill()
            except Exception:  # noqa: BLE001
                pass


class _Http:
    """OpenAI-compatible chat endpoint (vLLM serving Nuqta on EC2)."""

    def __init__(self) -> None:
        self.base = settings.nuqta_url.rstrip("/")
        self.model = settings.nuqta_model_name or self._first_model()
        self.device_name = f"remote {self.base}"

    def _first_model(self) -> str:
        with urllib.request.urlopen(self.base + "/v1/models", timeout=10) as r:
            data = json.load(r)
        return data["data"][0]["id"]

    def read(self, image: Image.Image) -> dict:
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=92)
        body = {"model": self.model, "temperature": 0, "max_tokens": 2048, "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}},
            {"type": "text", "text": MARKDOWN_PROMPT}]}]}
        req = urllib.request.Request(self.base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        started = time.perf_counter()
        with urllib.request.urlopen(req, timeout=settings.nuqta_timeout_s) as r:
            data = json.load(r)
        return {"text": data["choices"][0]["message"]["content"], "model_seconds": round(time.perf_counter() - started, 2),
                "looped": False}


class _Local:
    """Nuqta inside this process (CUDA servers where the main environment has GPU torch)."""

    def __init__(self) -> None:
        from nuqta import OCR

        self.ocr = OCR(nuqta_path(), backend="transformers", dtype=settings.nuqta_dtype, device_map=settings.nuqta_device)
        self.device_name = settings.nuqta_device

    def read(self, image: Image.Image) -> dict:
        started = time.perf_counter()
        result = self.ocr.read(image, mode="markdown")
        return {"text": result.text, "model_seconds": round(time.perf_counter() - started, 2), "looped": False}


def _load():
    backend = settings.nuqta_backend
    if backend == "http":
        return _Http()
    if backend == "local":
        return _Local()
    return _Worker()


def _available() -> str:
    if settings.nuqta_backend == "http":
        return "" if settings.nuqta_url else "QI_NUQTA_URL is not set"
    if not nuqta_path():
        return "Nuqta-Arabic-OCR-0.8B not found in the models folder (set QI_NUQTA_PATH)"
    if settings.nuqta_backend == "worker" and not Path(settings.nuqta_python).exists():
        return f"Nuqta Python environment not found at {settings.nuqta_python} (see docs/MODEL-SETUP.md)"
    return ""


runtime.register(Spec(
    name="ocr", title="Receipt reader (Nuqta OCR)", model="Nuqta-Arabic-OCR-0.8B · " + settings.nuqta_backend,
    lane="gpu", est_gb=2.5, loader=_load, enabled=lambda: settings.enable_ocr, available=_available))


# ---------------------------------------------------------------- public API

def open_image(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


def read_receipt(data: bytes) -> dict:
    """Bytes of a receipt photo -> {text, header..., lines[...], timing}. Every row stays visible for review."""
    image = open_image(data)
    out, timing = runtime.run("ocr", lambda m: m.read(image))
    parsed = receipt_parse.parse_reading(out["text"])
    for line in parsed["lines"]:
        line["match"] = receipt_parse.match_item(line.get("item") or "") if line.get("item") else \
            {"catalogue_item": None, "score": 0.0, "via": "", "status": "review"}
        line["warnings"] = receipt_parse.line_warnings(line)
    parsed["raw_text"] = out["text"]
    parsed["looped"] = out.get("looped", False)
    parsed["engine"] = "nuqta-0.8b"
    parsed["timing"] = {**timing, "model_seconds": out.get("model_seconds")}
    return parsed
