"""Speech to text with Whisper (faster-whisper / CTranslate2).

Default model: small.en (already on this laptop). English models handle Indian-accented English; set
QI_WHISPER_MODEL=large-v3-turbo (or a local CTranslate2 folder) on a GPU server for better accuracy.
The catalogue product names are given to Whisper as a hint (initial prompt) so 'capsicum' or 'brinjal' are
spelled the way the catalogue spells them. The text is only a proposal: qi/voice_commands.py parses it and the
user must confirm every change.
"""
from __future__ import annotations

import io
import os
from pathlib import Path

from qi.config import settings

from .runtime import Spec, runtime, torch_device


def _resolve() -> str:
    name = settings.whisper_model
    if Path(name).exists():
        return name
    repo = f"models--Systran--faster-whisper-{name}"
    for hub in [Path(os.environ.get("HF_HOME", "")) / "hub", Path.home() / ".cache" / "huggingface" / "hub",
                settings.models_dir / ".hf-cache" / "hub"]:
        snaps = hub / repo / "snapshots"
        if snaps.exists():
            for snap in sorted(snaps.iterdir()):
                if (snap / "model.bin").exists():
                    return str(snap)
    return ""


class Whisper:
    def __init__(self) -> None:
        from faster_whisper import WhisperModel

        device = "cuda" if torch_device() == "cuda" else "cpu"
        compute = settings.whisper_compute if settings.whisper_compute != "auto" else (
            "int8_float16" if device == "cuda" else "int8")
        self.model = WhisperModel(_resolve(), device=device, compute_type=compute,
                                  cpu_threads=min(8, os.cpu_count() or 4))
        self.device_name = f"{device} ({compute})"
        self.english_only = settings.whisper_model.endswith(".en")

    def transcribe(self, audio: bytes, hint_words: list[str]) -> dict:
        prompt = "Goods receiving. " + ", ".join(hint_words[:60]) + ". Kilograms, grams, reject, confirm, change quantity."
        segments, info = self.model.transcribe(
            io.BytesIO(audio), language="en" if self.english_only else None, beam_size=5, vad_filter=True,
            initial_prompt=prompt, condition_on_previous_text=False)
        segs = list(segments)
        text = " ".join(s.text.strip() for s in segs).strip()
        avg_logprob = sum(s.avg_logprob for s in segs) / len(segs) if segs else None
        return {"text": text, "language": info.language, "duration_s": round(info.duration, 2),
                "avg_logprob": None if avg_logprob is None else round(avg_logprob, 3)}


def _available() -> str:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return "faster-whisper is not installed"
    return "" if _resolve() else f"Whisper model '{settings.whisper_model}' not found (see docs/MODEL-SETUP.md)"


runtime.register(Spec(
    name="whisper", title="Voice entry (Whisper)", model=f"faster-whisper {settings.whisper_model}",
    lane="gpu" if torch_device() == "cuda" else "cpu", est_gb=1.0, loader=Whisper,
    enabled=lambda: settings.enable_voice, available=_available))


def transcribe(audio: bytes, hint_words: list[str]) -> dict:
    out, timing = runtime.run("whisper", lambda m: m.transcribe(audio, hint_words))
    return {**out, "timing": timing}
