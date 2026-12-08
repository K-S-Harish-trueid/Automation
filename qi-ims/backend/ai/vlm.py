"""Qwen3-VL (vision-language model) used only as a second opinion that describes visible defects.

This laptop: OpenVINO GenAI VLMPipeline with Qwen3-VL-2B-Instruct int4 on the Intel GPU (falls back to CPU).
CUDA servers: set QI_VLM_PATH to a transformers checkpoint; it is loaded with transformers on the GPU.
Our benchmark (Experiments/freshness) found Qwen3-VL weak at catching rot (2B caught 32%, 4B 42%), so its answer
can only add doubt (see quality.merge_vlm).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
from PIL import Image

from qi.config import settings

from .runtime import Spec, runtime, torch_device


def vlm_path() -> str:
    return settings.resolve_model(settings.vlm_path, "Qwen3-VL-2B-Instruct-int4-ov", "Qwen3-VL-2B-Instruct")


class _OpenVINO:
    def __init__(self, path: str) -> None:
        import openvino_genai as genai

        self.genai = genai
        last = ""
        for dev in dict.fromkeys([settings.vlm_device, "CPU"]):
            try:
                self.pipe = genai.VLMPipeline(path, dev)
                self.device_name = f"{dev} (OpenVINO)"
                return
            except Exception as exc:  # noqa: BLE001
                last = f"{dev}: {exc}"
        raise RuntimeError("Qwen3-VL could not load: " + last)

    def ask(self, image: Image.Image, prompt: str, max_new_tokens: int = 200) -> str:
        import openvino as ov

        image = image.convert("RGB")
        image.thumbnail((768, 768))
        cfg = self.genai.GenerationConfig()
        cfg.max_new_tokens, cfg.do_sample = max_new_tokens, False
        out = self.pipe.generate(prompt, images=[ov.Tensor(np.array(image)[None])], generation_config=cfg)
        return out.texts[0] if hasattr(out, "texts") else str(out)


class _Transformers:
    def __init__(self, path: str) -> None:
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor

        self.torch = torch
        self.device_name = torch_device()
        self.processor = AutoProcessor.from_pretrained(path)
        self.model = AutoModelForImageTextToText.from_pretrained(
            path, dtype=torch.float16 if self.device_name == "cuda" else torch.float32,
            device_map=self.device_name).eval()

    def ask(self, image: Image.Image, prompt: str, max_new_tokens: int = 200) -> str:
        image = image.convert("RGB")
        image.thumbnail((768, 768))
        msgs = [{"role": "user", "content": [{"type": "image", "image": image}, {"type": "text", "text": prompt}]}]
        inputs = self.processor.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True,
                                                    return_tensors="pt").to(self.model.device)
        with self.torch.inference_mode():
            out = self.model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
        return self.processor.batch_decode(out[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0]


def _load():
    path = vlm_path()
    if (Path(path) / "openvino_language_model.xml").exists():
        return _OpenVINO(path)
    return _Transformers(path)


runtime.register(Spec(
    name="vlm", title="Visual reasoning (Qwen3-VL)", model=(vlm_path().replace("\\", "/").rsplit("/", 1)[-1] or "Qwen3-VL"),
    lane="gpu", est_gb=2.5, loader=_load, enabled=lambda: settings.enable_vlm,
    available=lambda: "" if vlm_path() else "Qwen3-VL model folder not found (set QI_VLM_PATH)"))


def parse_json(text: str):
    text = re.sub(r"<think>.*?</think>|```(?:json)?", "", text or "", flags=re.S)
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        return json.loads(text[a:b + 1])
    except json.JSONDecodeError:
        return None
