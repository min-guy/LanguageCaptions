# ruff: noqa: BLE001, S110  (probing/IO boundaries must never raise)
"""Hardware probe, profile classification, simulated profiles (PRODUCTION_PLAN A4.1/A4.2).

Simulation: set ``LLA_FAKE_HW`` to ``cpu_only|low|mid|high|ultra``, a path to a JSON file, or an inline
JSON object. JSON values override the preset fields (``base`` selects the preset, default ``low``) and
the profile is re-classified unless ``profile`` is given.
"""

from __future__ import annotations

import ctypes
import hashlib
import importlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from app.contracts import GpuInfo, HardwareProfile
from app.contracts.generated.HardwareProfile import Benchmark

from .paths import models_dir, nearest_existing

log = logging.getLogger(__name__)

ProfileName = Literal["cpu_only", "low", "mid", "high", "ultra"]
PROFILES: tuple[ProfileName, ...] = ("cpu_only", "low", "mid", "high", "ultra")

#: VRAM kept free for the desktop compositor (A4.4).
VRAM_RESERVE_GB = 0.5
#: RAM kept for OS + browser + app (A4.4).
RAM_RESERVE_GB = 6.0

GIB = 1024**3


def classify_profile(vram_gb: float | None, cuda_usable: bool) -> ProfileName:
    """A4.2 detection rule. Thresholds sit between the plan's bands so real cards map sensibly
    (6 GB cards report ~5.9, 24 GB cards ~23.5, 3 GB cards ~2.9-3.0)."""
    if not cuda_usable or vram_gb is None or vram_gb < 2.9:
        return "cpu_only"
    if vram_gb < 5.5:
        return "low"
    if vram_gb < 10.5:
        return "mid"
    if vram_gb < 22.0:
        return "high"
    return "ultra"


def ram_budget_gb(total_gb: float) -> float:
    """RAM the engine may use for CPU models (total minus room for the OS and browser)."""
    return round(max(0.0, total_gb - RAM_RESERVE_GB), 2)


# ---------------------------------------------------------------- GPU

def _nvml_gpu() -> GpuInfo | None:
    try:
        pynvml = importlib.import_module("pynvml")
    except ImportError:
        return None
    try:
        pynvml.nvmlInit()
    except Exception as e:  # no driver / no NVIDIA GPU
        log.debug("NVML unavailable: %s", e)
        return None
    try:
        count = pynvml.nvmlDeviceGetCount()
        best: tuple[int, Any] | None = None
        for i in range(count):
            h = pynvml.nvmlDeviceGetHandleByIndex(i)
            total = int(pynvml.nvmlDeviceGetMemoryInfo(h).total)
            if best is None or total > best[0]:
                best = (total, h)
        if best is None:
            return None
        handle = best[1]
        mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
        name = pynvml.nvmlDeviceGetName(handle)
        name = name.decode() if isinstance(name, bytes) else str(name)
        driver = pynvml.nvmlSystemGetDriverVersion()
        driver = driver.decode() if isinstance(driver, bytes) else str(driver)
        cc: str | None = None
        try:
            major, minor = pynvml.nvmlDeviceGetCudaComputeCapability(handle)
            cc = f"{major}.{minor}"
        except Exception:
            pass
        return GpuInfo(
            vendor="nvidia",
            name=name,
            vramTotalGb=round(int(mem.total) / GIB, 2),
            vramFreeGb=round(int(mem.free) / GIB, 2),
            driver=driver,
            cudaUsable=False,
            computeCapability=cc,
        )
    except Exception as e:
        log.debug("NVML query failed: %s", e)
        return None
    finally:
        try:
            pynvml.nvmlShutdown()
        except Exception:
            pass


def _nvidia_smi_gpu() -> GpuInfo | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.total,memory.free,driver_version,compute_cap",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, check=True,
        ).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    best: GpuInfo | None = None
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue
        try:
            total = float(parts[1]) / 1024
            free = float(parts[2]) / 1024
        except ValueError:
            continue
        cc = parts[4] if len(parts) > 4 and re.fullmatch(r"\d+\.\d+", parts[4]) else None
        gpu = GpuInfo(vendor="nvidia", name=parts[0], vramTotalGb=round(total, 2),
                      vramFreeGb=round(free, 2), driver=parts[3], cudaUsable=False,
                      computeCapability=cc)
        if best is None or gpu.vramTotalGb > best.vramTotalGb:
            best = gpu
    return best


def cuda_usable() -> bool:
    """True if a CUDA device can be used. Never raises; works without ctranslate2 installed
    (falls back to loading libcuda and calling cuInit)."""
    if os.environ.get("LLA_FORCE_NO_CUDA"):
        return False
    try:
        ctranslate2 = importlib.import_module("ctranslate2")

        return int(ctranslate2.get_cuda_device_count()) > 0
    except ImportError:
        pass
    except Exception as e:
        log.debug("ctranslate2 CUDA check failed: %s", e)
        return False
    for lib in ("libcuda.so.1", "nvcuda.dll", "libcuda.dylib"):
        try:
            cu = ctypes.CDLL(lib)
        except OSError:
            continue
        try:
            return int(cu.cuInit(0)) == 0
        except Exception:
            return False
    return False


def detect_gpu() -> GpuInfo | None:
    """The first NVIDIA GPU (name, VRAM, CUDA usability), or None."""
    gpu = _nvml_gpu() or _nvidia_smi_gpu()
    if gpu is None:
        return None
    return gpu.model_copy(update={"cudaUsable": cuda_usable()})


# ---------------------------------------------------------------- CPU / RAM / disk

def cpu_flags() -> set[str]:
    """CPU feature flags (avx2, avx512…) from /proc/cpuinfo."""
    flags: set[str] = set()
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith(("flags", "Features")):
                    flags.update(line.split(":", 1)[1].split())
                    break
    except OSError:
        pass
    if not flags:
        try:
            cpuinfo = importlib.import_module("cpuinfo")

            flags.update(cpuinfo.get_cpu_info().get("flags", []))
        except Exception as e:
            log.debug("py-cpuinfo failed: %s", e)
    return {f.lower() for f in flags}


def machine_id() -> str:
    """Stable anonymous id of this machine (hash of /etc/machine-id)."""
    for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            raw = Path(p).read_text(encoding="utf-8").strip()
            if raw:
                return hashlib.sha256(raw.encode()).hexdigest()[:16]
        except OSError:
            continue
    return hashlib.sha256(f"{platform.node()}-{uuid.getnode()}".encode()).hexdigest()[:16]


def _disk_free_gb(path: Path | None = None) -> float:
    target = nearest_existing(path or models_dir())
    return round(shutil.disk_usage(target).free / GIB, 2)


_benchmark_hook: Callable[[], Benchmark] | None = None


def set_benchmark_hook(fn: Callable[[], Benchmark] | None) -> None:
    """Register the first-run benchmark (A4.1); the AI plugin installs one that uses the real models."""
    global _benchmark_hook
    _benchmark_hook = fn


def run_benchmark() -> Benchmark:
    """Optional ~30 s benchmark (Whisper on a 10 s clip, LLM tokens/s); empty when no hook/models."""
    if _benchmark_hook is not None:
        try:
            return _benchmark_hook()
        except Exception as e:
            log.warning("benchmark failed: %s", e)
    return Benchmark()


def probe_real(*, benchmark: bool = False) -> HardwareProfile:
    """Probe the real hardware and classify it into a profile; optionally run the benchmark."""
    import psutil

    vm = psutil.virtual_memory()
    total = round(vm.total / GIB, 2)
    flags = cpu_flags()
    gpu = detect_gpu()
    usable = bool(gpu and gpu.cudaUsable)
    return HardwareProfile(
        machineId=machine_id(),
        os=f"{platform.system()} {platform.release()}",
        gpu=gpu,
        ramTotalGb=total,
        ramAvailableGb=round(vm.available / GIB, 2),  # swap deliberately ignored
        ramBudgetGb=ram_budget_gb(total),
        cpuCores=psutil.cpu_count(logical=False) or psutil.cpu_count() or 1,
        avx2="avx2" in flags,
        avx512=any(f.startswith("avx512") for f in flags),
        diskFreeGb=_disk_free_gb(),
        profile=classify_profile(gpu.vramTotalGb if gpu else None, usable),
        benchmark=run_benchmark() if benchmark else None,
        detectedAt=datetime.now(UTC).isoformat(timespec="seconds"),
    )


# ---------------------------------------------------------------- simulation

_FAKE: dict[str, dict[str, Any]] = {
    "cpu_only": {"gpu": None, "ramTotalGb": 16.0, "cpuCores": 4},
    "low": {"gpu": {"name": "NVIDIA GeForce RTX 3050 Laptop GPU (simulated)", "vramTotalGb": 4.0,
                    "computeCapability": "8.6"}, "ramTotalGb": 16.0, "cpuCores": 6},
    "mid": {"gpu": {"name": "NVIDIA GeForce RTX 3060 Ti (simulated)", "vramTotalGb": 8.0,
                    "computeCapability": "8.6"}, "ramTotalGb": 32.0, "cpuCores": 8},
    "high": {"gpu": {"name": "NVIDIA GeForce RTX 4080 (simulated)", "vramTotalGb": 16.0,
                     "computeCapability": "8.9"}, "ramTotalGb": 32.0, "cpuCores": 12},
    "ultra": {"gpu": {"name": "NVIDIA GeForce RTX 4090 (simulated)", "vramTotalGb": 24.0,
                      "computeCapability": "8.9"}, "ramTotalGb": 64.0, "cpuCores": 16},
}


def fake_profile(spec: str) -> HardwareProfile:
    """Build a simulated profile from a preset name, a JSON file path, or inline JSON."""
    spec = spec.strip()
    overrides: dict[str, Any] = {}
    if spec in _FAKE:
        base = spec
    else:
        text = spec if spec.startswith("{") else Path(spec).expanduser().read_text(encoding="utf-8")
        overrides = json.loads(text)
        base = str(overrides.pop("base", "low"))
        if base not in _FAKE:
            raise ValueError(f"unknown base profile {base!r}")
    data: dict[str, Any] = json.loads(json.dumps(_FAKE[base]))  # deep copy
    for k, v in overrides.items():
        if k == "gpu" and isinstance(v, dict) and isinstance(data.get("gpu"), dict):
            data["gpu"].update(v)
        else:
            data[k] = v
    gpu_d = data.get("gpu")
    if gpu_d is not None:
        gpu_d.setdefault("vendor", "nvidia")
        gpu_d.setdefault("cudaUsable", True)
        gpu_d.setdefault("vramFreeGb", gpu_d["vramTotalGb"])
        gpu_d.setdefault("driver", "simulated")
    gpu = GpuInfo.model_validate(gpu_d) if gpu_d else None
    total = float(data["ramTotalGb"])
    profile = data.get("profile") or classify_profile(
        gpu.vramTotalGb if gpu else None, bool(gpu and gpu.cudaUsable)
    )
    return HardwareProfile(
        machineId=data.get("machineId", f"fake-{base}"),
        os=data.get("os", "Simulated"),
        gpu=gpu,
        ramTotalGb=total,
        ramAvailableGb=float(data.get("ramAvailableGb", total * 0.7)),
        ramBudgetGb=ram_budget_gb(total),
        cpuCores=int(data["cpuCores"]),
        avx2=bool(data.get("avx2", True)),
        avx512=bool(data.get("avx512", False)),
        diskFreeGb=float(data.get("diskFreeGb", 500.0)),
        profile=cast(ProfileName, profile),
        detectedAt=datetime.now(UTC).isoformat(timespec="seconds"),
    )


# ---------------------------------------------------------------- public API

_lock = threading.Lock()
_cached: HardwareProfile | None = None


def probe(*, benchmark: bool = False) -> HardwareProfile:
    """Fresh probe (honours LLA_FAKE_HW). Never raises for missing GPU/libs."""
    fake = os.environ.get("LLA_FAKE_HW")
    if fake:
        return fake_profile(fake)
    return probe_real(benchmark=benchmark)


def get_profile(refresh: bool = False) -> HardwareProfile:
    """Cached profile; ``refresh`` re-detects (Settings -> Re-detect)."""
    global _cached
    with _lock:
        if _cached is None or refresh or os.environ.get("LLA_FAKE_HW"):
            _cached = probe()
        return _cached


def reset_cache() -> None:
    """Forget the cached hardware profile (tests, re-probe after driver changes)."""
    global _cached
    with _lock:
        _cached = None
