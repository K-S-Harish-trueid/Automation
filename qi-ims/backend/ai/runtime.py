"""Model manager shared by every AI service.

- Lazy loading: nothing is loaded until a request needs it. Loaded models are reused between requests.
- Idle unloading: a background thread releases models unused for QI_IDLE_UNLOAD_MIN minutes.
- Accelerator budget: each model declares an estimate of accelerator memory. Before a load, least-recently-used
  models on the same accelerator are evicted so the sum stays under QI_GPU_BUDGET_GB. On CUDA the real free
  memory is also checked (nvidia-smi) so another project on the same GPU is never pushed into out-of-memory.
- Controlled queue: one job at a time per accelerator ("gpu", "npu"), up to 2 CPU jobs. At most QI_QUEUE_MAX
  jobs wait; beyond that callers get QueueFull (HTTP 429). A job waiting longer than QI_QUEUE_TIMEOUT_S gets
  QueueTimeout (HTTP 503).
- Measurements: queue wait, load time, inference time, process RSS and (where the platform reports it)
  accelerator memory are recorded for every run. Nothing is estimated or invented.
"""
from __future__ import annotations

import gc
import os
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

import psutil

from qi.config import settings

_PROC = psutil.Process(os.getpid())


class ServiceDisabled(RuntimeError):
    """The service is switched off or its model is not installed (HTTP 503)."""


class QueueFull(RuntimeError):
    """Too many jobs are waiting (HTTP 429)."""


class QueueTimeout(RuntimeError):
    """A job waited too long for its turn (HTTP 503)."""


@dataclass
class Spec:
    name: str                 # service key, e.g. "detector"
    title: str                # what the user sees
    model: str                # model id or path (shown in settings)
    lane: str                 # "gpu" | "npu" | "cpu"  (decides queueing and budget)
    est_gb: float             # accelerator memory estimate used for the budget (not a measurement)
    loader: Callable[[], Any]
    unloader: Callable[[Any], None] | None = None
    enabled: Callable[[], bool] = lambda: True
    available: Callable[[], str] = lambda: ""   # "" = ok, else why it cannot run


@dataclass
class Loaded:
    obj: Any
    device: str
    loaded_at: float
    last_used: float
    load_ms: float


@dataclass
class Run:
    ts: float
    service: str
    device: str
    ok: bool
    queue_ms: float
    load_ms: float
    infer_ms: float
    rss_mb: float
    accel_mb: float | None
    error: str = ""


@dataclass
class _Lane:
    slots: threading.Semaphore
    waiting: int = 0
    running: int = 0


def cuda_free_gb() -> float | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits", "-i", "0"],
                             capture_output=True, text=True, timeout=5, check=True).stdout
        return float(out.strip().splitlines()[0]) / 1024
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def cuda_used_mb() -> float | None:
    try:
        import torch
        if torch.cuda.is_available() and torch.cuda.is_initialized():
            return torch.cuda.memory_allocated(0) / 2**20
    except Exception:  # noqa: BLE001
        pass
    return None


def torch_device() -> str:
    """Device for in-process torch models: cuda when present (EC2/5090), else cpu. Intel GPU work runs through
    OpenVINO or the Nuqta worker, not in-process torch (the main venv has CPU torch)."""
    if settings.device in ("cpu", "cuda"):
        return settings.device
    try:
        import torch
        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:  # noqa: BLE001
        return "cpu"


class Runtime:
    def __init__(self) -> None:
        self.specs: dict[str, Spec] = {}
        self.loaded: dict[str, Loaded] = {}
        self.disabled: set[str] = set()
        self.runs: deque[Run] = deque(maxlen=500)
        self._load_lock = threading.RLock()
        self._lanes = {"gpu": _Lane(threading.Semaphore(1)), "npu": _Lane(threading.Semaphore(1)),
                       "cpu": _Lane(threading.Semaphore(2))}
        self._lane_lock = threading.Lock()
        self.on_run: Callable[[Run], None] | None = None
        threading.Thread(target=self._idle_watch, daemon=True, name="qi-idle-unload").start()

    # ---------------------------------------------------------------- registry
    def register(self, spec: Spec) -> None:
        self.specs[spec.name] = spec

    def is_enabled(self, name: str) -> bool:
        spec = self.specs[name]
        return name not in self.disabled and spec.enabled()

    def set_enabled(self, name: str, on: bool) -> None:
        if on:
            self.disabled.discard(name)
        else:
            self.disabled.add(name)
            self.unload(name)

    # ---------------------------------------------------------------- loading
    def _budget_used(self, lane: str, skip: str = "") -> float:
        return sum(self.specs[n].est_gb for n, l in self.loaded.items() if n != skip and self.specs[n].lane == lane)

    def get(self, name: str) -> tuple[Any, float]:
        """Return (model object, load milliseconds — 0 when it was already loaded)."""
        spec = self.specs[name]
        if not self.is_enabled(name):
            raise ServiceDisabled(f"{spec.title} is switched off in AI settings.")
        problem = spec.available()
        if problem:
            raise ServiceDisabled(f"{spec.title} is not available: {problem}")
        with self._load_lock:
            item = self.loaded.get(name)
            if item:
                item.last_used = time.time()
                return item.obj, 0.0
            if spec.lane == "gpu":
                # evict least-recently-used accelerator models until this one fits the budget
                while self._budget_used("gpu") + spec.est_gb > settings.gpu_budget_gb:
                    victims = sorted((l.last_used, n) for n, l in self.loaded.items() if self.specs[n].lane == "gpu")
                    if not victims:
                        break
                    self.unload(victims[0][1])
                free = cuda_free_gb() if torch_device() == "cuda" else None
                if free is not None and free < spec.est_gb + settings.gpu_min_free_gb:
                    raise ServiceDisabled(f"{spec.title} needs about {spec.est_gb:.1f} GB of GPU memory; only "
                                          f"{free:.1f} GB is free (another project is using the GPU). Try again later.")
            started = time.perf_counter()
            obj = spec.loader()
            ms = (time.perf_counter() - started) * 1000
            device = getattr(obj, "device_name", None) or spec.lane
            self.loaded[name] = Loaded(obj, str(device), time.time(), time.time(), ms)
            return obj, ms

    def unload(self, name: str) -> bool:
        with self._load_lock:
            item = self.loaded.pop(name, None)
            if not item:
                return False
            spec = self.specs[name]
            try:
                if spec.unloader:
                    spec.unloader(item.obj)
                elif hasattr(item.obj, "close"):
                    item.obj.close()
            finally:
                del item
                gc.collect()
                try:
                    import torch
                    if torch.cuda.is_available() and torch.cuda.is_initialized():
                        torch.cuda.empty_cache()
                except Exception:  # noqa: BLE001
                    pass
            return True

    def unload_all(self) -> None:
        for name in list(self.loaded):
            self.unload(name)

    def _idle_watch(self) -> None:
        while True:
            time.sleep(30)
            limit = settings.idle_unload_min * 60
            if limit <= 0:
                continue
            for name, item in list(self.loaded.items()):
                lane = self._lanes[self.specs[name].lane]
                if time.time() - item.last_used > limit and lane.running == 0:
                    self.unload(name)

    # ---------------------------------------------------------------- running
    def run(self, name: str, fn: Callable[[Any], Any]) -> tuple[Any, dict]:
        """Queue, load if needed, run fn(model) and measure. Returns (result, timing)."""
        spec = self.specs[name]
        if not self.is_enabled(name):
            raise ServiceDisabled(f"{spec.title} is switched off in AI settings.")
        lane = self._lanes[spec.lane]
        with self._lane_lock:
            if lane.waiting >= settings.queue_max:
                raise QueueFull(f"{spec.title} is busy ({lane.waiting} requests waiting). Try again shortly.")
            lane.waiting += 1
        queued = time.perf_counter()
        got = lane.slots.acquire(timeout=settings.queue_timeout_s)
        with self._lane_lock:
            lane.waiting -= 1
            if got:
                lane.running += 1
        if not got:
            raise QueueTimeout(f"{spec.title} did not get a turn within {settings.queue_timeout_s:.0f} s.")
        queue_ms = (time.perf_counter() - queued) * 1000
        load_ms = infer_ms = 0.0
        ok, error, device = False, "", spec.lane
        try:
            obj, load_ms = self.get(name)
            device = self.loaded[name].device if name in self.loaded else device
            started = time.perf_counter()
            result = fn(obj)
            infer_ms = (time.perf_counter() - started) * 1000
            ok = True
            if name in self.loaded:
                self.loaded[name].last_used = time.time()
            return result, {"service": name, "device": device, "queue_ms": round(queue_ms, 1),
                            "load_ms": round(load_ms, 1), "infer_ms": round(infer_ms, 1)}
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:500]
            raise
        finally:
            with self._lane_lock:
                lane.running -= 1
            lane.slots.release()
            accel = None
            obj = self.loaded.get(name)
            if obj is not None and hasattr(obj.obj, "accel_mb"):
                try:
                    accel = obj.obj.accel_mb()
                except Exception:  # noqa: BLE001
                    accel = None
            if accel is None:
                accel = cuda_used_mb()
            record = Run(time.time(), name, device, ok, round(queue_ms, 1), round(load_ms, 1), round(infer_ms, 1),
                         round(_PROC.memory_info().rss / 2**20, 1), None if accel is None else round(accel, 1), error)
            self.runs.append(record)
            if self.on_run:
                try:
                    self.on_run(record)
                except Exception:  # noqa: BLE001
                    pass

    # ---------------------------------------------------------------- status
    def status(self) -> dict:
        vm = psutil.virtual_memory()
        services = []
        for name, spec in self.specs.items():
            item = self.loaded.get(name)
            recent = [r for r in self.runs if r.service == name and r.ok]
            lane = self._lanes[spec.lane]
            services.append({
                "name": name, "title": spec.title, "model": spec.model, "lane": spec.lane, "est_gb": spec.est_gb,
                "enabled": self.is_enabled(name), "problem": spec.available() if self.is_enabled(name) else "",
                "loaded": bool(item), "device": item.device if item else None,
                "load_ms": round(item.load_ms, 1) if item else None,
                "idle_s": round(time.time() - item.last_used) if item else None,
                "runs": len(recent),
                "last_infer_ms": recent[-1].infer_ms if recent else None,
                "median_infer_ms": sorted(r.infer_ms for r in recent)[len(recent) // 2] if recent else None,
                "waiting": lane.waiting, "running": lane.running,
            })
        return {
            "services": services,
            "system": {
                "cpu_percent": psutil.cpu_percent(interval=None), "ram_used_gb": round(vm.used / 2**30, 2),
                "ram_total_gb": round(vm.total / 2**30, 2), "process_rss_gb": round(_PROC.memory_info().rss / 2**30, 2),
                "torch_device": torch_device(), "cuda_free_gb": cuda_free_gb(),
                "gpu_budget_gb": settings.gpu_budget_gb, "gpu_budget_used_gb": round(self._budget_used("gpu"), 2),
                "idle_unload_min": settings.idle_unload_min, "queue_max": settings.queue_max,
            },
        }


runtime = Runtime()
