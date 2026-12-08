"""SigLIP2 image-text model: vegetable identification and visual freshness scoring.

Device: on this laptop the vision encoder runs through OpenVINO on the Intel NPU (the IR converted earlier for the
Application server, Models/openvino/siglip2-vision.xml: fixed batch of 10 at 224 px), falling back to the CPU.
Text prompts are encoded once with torch on the CPU and cached. On CUDA servers everything runs in torch.
"""
from __future__ import annotations

import threading

import numpy as np
from PIL import Image

from qi.config import settings

from .runtime import Spec, runtime, torch_device

OV_BATCH = 10
OV_SIZE = 224


def siglip_path() -> str:
    return settings.resolve_model(settings.siglip_path, "siglip2-base-patch16-224", "siglip2-large-patch16-384")


class Siglip:
    def __init__(self) -> None:
        import torch
        from transformers import AutoModel, AutoProcessor

        self.torch = torch
        path = siglip_path()
        self.processor = AutoProcessor.from_pretrained(path)
        self.device = torch_device()
        self.model = AutoModel.from_pretrained(
            path, dtype=torch.float16 if self.device == "cuda" else torch.float32).to(self.device).eval()
        self.scale = float(self.model.logit_scale.exp().item())
        self.bias = float(self.model.logit_bias.item())
        self.ov = None
        self.device_name = self.device
        ir = settings.models_dir / "openvino" / "siglip2-vision.xml"
        if self.device == "cpu" and "base-patch16-224" in path and ir.exists() and settings.siglip_device:
            try:
                import openvino as ov
                core = ov.Core()
                core.set_property({"CACHE_DIR": str(settings.models_dir / "openvino" / "cache")})
                model = core.read_model(ir)
                for dev in dict.fromkeys([settings.siglip_device, "CPU"]):
                    if dev in core.available_devices:
                        try:
                            self.ov = core.compile_model(model, dev)
                            self.device_name = f"{dev} (OpenVINO)"
                            break
                        except Exception:  # noqa: BLE001 - driver or shape not supported: try the next device
                            continue
            except Exception:  # noqa: BLE001
                self.ov = None
        self._text_cache: dict[str, np.ndarray] = {}
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- embeddings
    def embed_images(self, images: list[Image.Image]) -> np.ndarray:
        if not images:
            return np.zeros((0, 1), dtype=np.float32)
        images = [im.convert("RGB") for im in images]
        if self.ov is not None:
            out = []
            for i in range(0, len(images), OV_BATCH):
                chunk = images[i:i + OV_BATCH]
                px = self.processor.image_processor(chunk, return_tensors="np")["pixel_values"].astype(np.float32)
                batch = np.zeros((OV_BATCH, *px.shape[1:]), dtype=np.float32)
                batch[:len(px)] = px
                vec = self.ov(batch)[0][:len(px)]
                out.append(vec / np.linalg.norm(vec, axis=1, keepdims=True))
            return np.concatenate(out).astype(np.float32)
        torch = self.torch
        out = []
        with torch.inference_mode():
            for i in range(0, len(images), 16):
                px = self.processor.image_processor(images[i:i + 16], return_tensors="pt")["pixel_values"]
                px = px.to(self.device, self.model.dtype)
                f = self.model.get_image_features(pixel_values=px)
                f = getattr(f, "pooler_output", f)
                out.append(torch.nn.functional.normalize(f.float(), dim=-1).cpu().numpy())
        return np.concatenate(out).astype(np.float32)

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        missing = [t for t in dict.fromkeys(texts) if t not in self._text_cache]
        if missing:
            torch = self.torch
            with torch.inference_mode():
                ids = self.processor(text=missing, padding="max_length", max_length=64, truncation=True,
                                     return_tensors="pt")["input_ids"].to(self.device)
                f = self.model.get_text_features(input_ids=ids)
                f = getattr(f, "pooler_output", f)
                vecs = torch.nn.functional.normalize(f.float(), dim=-1).cpu().numpy()
            for t, v in zip(missing, vecs):
                self._text_cache[t] = v
        return np.stack([self._text_cache[t] for t in texts])

    def logits(self, image_vecs: np.ndarray, texts: list[str]) -> np.ndarray:
        """(n_images, n_texts) SigLIP logits = scale * cosine + bias."""
        return image_vecs @ self.embed_texts(texts).T * self.scale + self.bias


def _available() -> str:
    return "" if siglip_path() else "SigLIP2 model folder not found (set QI_SIGLIP_PATH)"


runtime.register(Spec(
    name="siglip", title="Vegetable identification & freshness (SigLIP2)",
    model=(siglip_path().replace("\\", "/").rsplit("/", 1)[-1] or "SigLIP2"), lane="npu", est_gb=0.0,
    loader=Siglip, enabled=lambda: settings.enable_identify or settings.enable_quality, available=_available))


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def softmax(x, axis=-1):
    e = np.exp(x - x.max(axis=axis, keepdims=True))
    return e / e.sum(axis=axis, keepdims=True)
