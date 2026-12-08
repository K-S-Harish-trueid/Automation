"""All settings come from environment variables (optionally a .env file next to the backend folder).

Nothing here is secret by default. QI_SECRET_KEY must be set in production; a random one is generated and
stored in data/secret.key on first start for local development so sessions survive restarts.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2]          # qi-ims/
BACKEND = APP_ROOT / "backend"


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader: KEY=VALUE lines, # comments. Real environment variables win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(APP_ROOT / ".env")


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def env_bool(key: str, default: bool) -> bool:
    return env(key, "1" if default else "0").strip().lower() in ("1", "true", "yes", "on")


def env_float(key: str, default: float) -> float:
    try:
        return float(env(key, str(default)))
    except ValueError:
        return default


def env_path(key: str, default: Path) -> Path:
    value = env(key)
    return Path(value).expanduser() if value else default


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: env_path("QI_DATA_DIR", APP_ROOT / "data"))
    models_dir: Path = field(default_factory=lambda: env_path("QI_MODELS_DIR", APP_ROOT.parents[1] / "Models"))
    host: str = field(default_factory=lambda: env("QI_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(env("QI_PORT", "8800")))
    secure_cookies: bool = field(default_factory=lambda: env_bool("QI_SECURE_COOKIES", False))
    session_hours: float = field(default_factory=lambda: env_float("QI_SESSION_HOURS", 12))
    max_upload_mb: float = field(default_factory=lambda: env_float("QI_MAX_UPLOAD_MB", 15))
    demo_data: bool = field(default_factory=lambda: env_bool("QI_DEMO_DATA", True))

    # ---- AI runtime -------------------------------------------------------------------------------------
    device: str = field(default_factory=lambda: env("QI_DEVICE", "auto"))          # auto | cuda | cpu
    gpu_budget_gb: float = field(default_factory=lambda: env_float("QI_GPU_BUDGET_GB", 6.0))
    gpu_min_free_gb: float = field(default_factory=lambda: env_float("QI_GPU_MIN_FREE_GB", 1.0))
    idle_unload_min: float = field(default_factory=lambda: env_float("QI_IDLE_UNLOAD_MIN", 15))
    queue_max: int = field(default_factory=lambda: int(env("QI_QUEUE_MAX", "8")))
    queue_timeout_s: float = field(default_factory=lambda: env_float("QI_QUEUE_TIMEOUT_S", 120))

    # services: each can be switched off; a switched-off service returns 503, never simulated output
    enable_ocr: bool = field(default_factory=lambda: env_bool("QI_ENABLE_OCR", True))
    enable_detect: bool = field(default_factory=lambda: env_bool("QI_ENABLE_DETECT", True))
    enable_identify: bool = field(default_factory=lambda: env_bool("QI_ENABLE_IDENTIFY", True))
    enable_quality: bool = field(default_factory=lambda: env_bool("QI_ENABLE_QUALITY", True))
    enable_vlm: bool = field(default_factory=lambda: env_bool("QI_ENABLE_VLM", True))
    enable_voice: bool = field(default_factory=lambda: env_bool("QI_ENABLE_VOICE", True))

    # Nuqta OCR backends:
    #   "worker" = a separate Python process (QI_NUQTA_PYTHON) that keeps Nuqta loaded; on this laptop that is the
    #              torch-XPU environment in runtime/nuqta-xpu (Intel Arc GPU). Ending the process frees all memory.
    #   "http"   = an OpenAI-compatible server, e.g. vLLM on EC2 (QI_NUQTA_URL)
    #   "local"  = transformers inside this process (CUDA machines)
    nuqta_backend: str = field(default_factory=lambda: env("QI_NUQTA_BACKEND", "worker"))
    nuqta_python: str = field(default_factory=lambda: env("QI_NUQTA_PYTHON", str(
        APP_ROOT / "runtime" / "nuqta-xpu" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))))
    nuqta_device: str = field(default_factory=lambda: env("QI_NUQTA_DEVICE", "xpu"))       # xpu | cuda | cpu
    nuqta_dtype: str = field(default_factory=lambda: env("QI_NUQTA_DTYPE", "float16"))
    vlm_device: str = field(default_factory=lambda: env("QI_VLM_DEVICE", "GPU"))           # OpenVINO device
    siglip_device: str = field(default_factory=lambda: env("QI_SIGLIP_DEVICE", "NPU"))     # OpenVINO device
    nuqta_url: str = field(default_factory=lambda: env("QI_NUQTA_URL", "http://127.0.0.1:8601"))
    nuqta_model_name: str = field(default_factory=lambda: env("QI_NUQTA_MODEL_NAME", ""))   # empty = ask /v1/models
    nuqta_path: str = field(default_factory=lambda: env("QI_NUQTA_PATH", ""))
    nuqta_timeout_s: float = field(default_factory=lambda: env_float("QI_NUQTA_TIMEOUT_S", 180))

    detector_path: str = field(default_factory=lambda: env("QI_DETECTOR_PATH", "IDEA-Research/grounding-dino-tiny"))
    siglip_path: str = field(default_factory=lambda: env("QI_SIGLIP_PATH", ""))
    freshness_head: str = field(default_factory=lambda: env("QI_FRESHNESS_HEAD", ""))       # optional saved classifier
    vlm_path: str = field(default_factory=lambda: env("QI_VLM_PATH", ""))
    whisper_model: str = field(default_factory=lambda: env("QI_WHISPER_MODEL", "small.en"))
    whisper_compute: str = field(default_factory=lambda: env("QI_WHISPER_COMPUTE", "auto"))

    # RMS integration (the existing inventory system). "stub" writes to a local JSON outbox only.
    rms_mode: str = field(default_factory=lambda: env("QI_RMS_MODE", "stub"))
    rms_url: str = field(default_factory=lambda: env("QI_RMS_URL", ""))
    rms_token: str = field(default_factory=lambda: env("QI_RMS_TOKEN", ""))

    def resolve_model(self, value: str, *candidates: str) -> str:
        """A configured path or hub id, else the first candidate folder that exists under models_dir."""
        if value:
            return value
        for name in candidates:
            path = self.models_dir / name
            if path.exists():
                return str(path)
        return ""

    @property
    def secret_key(self) -> bytes:
        value = env("QI_SECRET_KEY")
        if value:
            return value.encode()
        path = self.data_dir / "secret.key"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(secrets.token_hex(32), encoding="utf-8")
        return path.read_text(encoding="utf-8").strip().encode()


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
(settings.data_dir / "uploads").mkdir(exist_ok=True)
if env("HF_HOME") == "" and (settings.models_dir / ".hf-cache").exists():
    os.environ["HF_HOME"] = str(settings.models_dir / ".hf-cache")
