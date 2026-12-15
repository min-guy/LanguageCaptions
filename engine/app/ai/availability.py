"""Availability rules (A4.4) and per-profile defaults (A4.2).

VRAM budget  = GPU total VRAM - 0.5 GB desktop reserve (0 when CUDA is unusable)
RAM budget   = total RAM - 6 GB (HardwareProfile.ramBudgetGb; swap is never counted)
need         = weights + KV cache for 4k context (LLMs), or weights; ``minVramGbFullGpu`` raises it.

* fits in VRAM budget                         -> full_gpu (gpu)
* LLM, weights+kv <= VRAM budget + RAM budget -> slower (cpu_offload / cpu without GPU)
* ASR/MT/OCR that do not need CUDA, weights <= RAM budget -> slower (cpu)
* otherwise / needs CUDA we lack / not installed and disk too small -> unavailable (+ reason)
The profile default of each role is reported as ``recommended`` when it is runnable.
"""

from __future__ import annotations

from app.contracts import HardwareProfile, ModelAvailability, ModelRegistryEntry

from .hardware import VRAM_RESERVE_GB
from .registry import Registry

ROLES = ("asr", "mt", "llm", "ocr")
_EPS = 1e-6

#: A4.2 defaults. ``mt`` on Ultra is LLM translation (the translate workstream decides what to do
#: with an ``llm-*`` id in the mt role).
PROFILE_DEFAULTS: dict[str, dict[str, str]] = {
    "cpu_only": {"asr": "asr-whisper-small-int8", "mt": "mt-nllb-600m-ct2-int8",
                 "llm": "llm-qwen3-1.7b-q4", "ocr": "ocr-rapidocr-ppocrv4-ch"},
    "low": {"asr": "asr-whisper-large-v3-turbo-int8", "mt": "mt-hymt2-1.8b-q4",
            "llm": "llm-qwen3-4b-instruct-q4", "ocr": "ocr-rapidocr-ppocrv4-ch"},
    "mid": {"asr": "asr-whisper-large-v3-int8", "mt": "mt-hymt2-7b-q4",
            "llm": "llm-qwen3-8b-q4", "ocr": "ocr-rapidocr-ppocrv4-ch"},
    "high": {"asr": "asr-whisper-large-v3-fp16", "mt": "mt-hymt2-7b-q8",
             "llm": "llm-qwen3-14b-q4", "ocr": "ocr-rapidocr-ppocrv4-ch"},
    "ultra": {"asr": "asr-whisper-large-v3-fp16", "mt": "llm-qwen3-32b-q4",
              "llm": "llm-qwen3-32b-q4", "ocr": "ocr-rapidocr-ppocrv4-ch"},
}


def default_models(profile: str) -> dict[str, str]:
    """Default model id per role for a hardware profile (Low/Mid/High/Ultra)."""
    return dict(PROFILE_DEFAULTS[profile])


def vram_budget_gb(hw: HardwareProfile) -> float:
    """VRAM the models may use: detected VRAM minus the safety reserve (0 without a usable GPU)."""
    if hw.gpu is None or not hw.gpu.cudaUsable:
        return 0.0
    return max(0.0, round(hw.gpu.vramTotalGb - VRAM_RESERVE_GB, 3))


def _gb(x: float) -> str:
    return f"{x:.1f} GB"


def _tps(spec: ModelRegistryEntry, which: str) -> float | None:
    hint = spec.speedHint
    if hint is None:
        return None
    return hint.fullGpuTps if which == "gpu" else hint.offloadTps


def base_availability(
    spec: ModelRegistryEntry, hw: HardwareProfile, *, installed: bool = False
) -> ModelAvailability:
    """Availability ignoring the "recommended" badge."""
    req = spec.requires
    if spec.kind == "asset":
        size = spec.file.sizeGb if spec.file else req.weightsGb
        if not installed and size > hw.diskFreeGb:
            return ModelAvailability(
                status="unavailable", recommended=False, placement="none",
                reason=f"Needs {_gb(size)} of disk; only {_gb(hw.diskFreeGb)} free")
        return ModelAvailability(status="full_gpu", recommended=False, placement="none")

    vram = vram_budget_gb(hw)
    has_gpu = vram > 0
    need_gpu = req.weightsGb + (req.kvGbPer4kCtx or 0.0)
    if req.minVramGbFullGpu is not None:
        need_gpu = max(need_gpu, req.minVramGbFullGpu)
    ram = hw.ramBudgetGb
    gpu_desc = (f"{_gb(hw.gpu.vramTotalGb)} VRAM" if hw.gpu and hw.gpu.cudaUsable else "no usable GPU")
    this_device = f"this device has {gpu_desc} + {_gb(ram)} usable RAM"

    if not installed and spec.file and spec.file.sizeGb > hw.diskFreeGb:
        return ModelAvailability(
            status="unavailable", recommended=False, placement="none",
            reason=f"Needs {_gb(spec.file.sizeGb)} of free disk to download; only "
                   f"{_gb(hw.diskFreeGb)} free")

    if has_gpu and need_gpu <= vram + _EPS:
        return ModelAvailability(status="full_gpu", recommended=False, placement="gpu",
                                 estimatedTps=_tps(spec, "gpu"))
    if req.needsCuda:
        why = ("Needs an NVIDIA GPU with CUDA; none is usable on this device" if not has_gpu
               else f"Needs {_gb(need_gpu)} of free VRAM; {this_device}")
        return ModelAvailability(status="unavailable", recommended=False, placement="none",
                                 reason=why)

    total_need = req.weightsGb + (req.kvGbPer4kCtx or 0.0)
    if spec.kind == "llm" or spec.backend == "llamacpp":
        if total_need <= vram + ram + _EPS:
            tps = _tps(spec, "offload")
            if has_gpu:
                placement = "cpu_offload"
                how = f"Needs {_gb(need_gpu)} VRAM for full GPU speed; runs with CPU offload"
            else:
                placement = "cpu"
                tps = tps * 0.7 if tps else None
                how = "No usable GPU; runs on CPU"
            speed = f" (~{tps:.0f} tokens/s)" if tps and tps >= 3 else (
                f" (~{tps:.1f} tokens/s)" if tps else "")
            return ModelAvailability(
                status="slower", recommended=False, placement=placement,  # type: ignore[arg-type]
                estimatedTps=tps, reason=how + speed)
        return ModelAvailability(
            status="unavailable", recommended=False, placement="none",
            reason=f"Needs {_gb(total_need)}; {this_device}")

    # asr / mt / ocr: CPU fallback when it fits in the RAM budget
    if req.weightsGb <= ram + _EPS:
        tps = _tps(spec, "gpu")
        return ModelAvailability(
            status="slower", recommended=False, placement="cpu",
            estimatedTps=round(tps * 0.15, 1) if tps else None,
            reason=("Runs on CPU (slower)" if not has_gpu
                    else f"Needs {_gb(need_gpu)} VRAM for GPU speed; runs on CPU (slower)"))
    return ModelAvailability(
        status="unavailable", recommended=False, placement="none",
        reason=f"Needs {_gb(req.weightsGb)}; {this_device}")


def estimate_availability(
    spec: ModelRegistryEntry,
    hw: HardwareProfile,
    *,
    installed: bool = False,
    defaults: dict[str, str] | None = None,
) -> ModelAvailability:
    """Availability of one registry entry on this machine (status, placement, reason)."""
    av = base_availability(spec, hw, installed=installed)
    if av.status != "unavailable" and spec.kind != "asset":
        defaults = defaults if defaults is not None else default_models(hw.profile)
        if spec.id in defaults.values():
            return av.model_copy(update={"status": "recommended", "recommended": True})
    return av


def choose_defaults(hw: HardwareProfile, registry: Registry) -> dict[str, str]:
    """Profile defaults, falling back to the best runnable model of a role if the default is not
    runnable here (e.g. a simulated or odd device)."""
    chosen = default_models(hw.profile)
    for role in ROLES:
        item = registry.get(chosen.get(role, ""))
        if item and base_availability(item.entry, hw, installed=True).status != "unavailable":
            continue
        cands = [i for i in registry.by_kind(role)
                 if base_availability(i.entry, hw, installed=True).status != "unavailable"]
        cands.sort(key=lambda i: (base_availability(i.entry, hw, installed=True).status != "full_gpu",
                                  -i.entry.quality, i.entry.requires.weightsGb))
        if cands:
            chosen[role] = cands[0].id
        else:
            chosen.pop(role, None)
    return chosen
