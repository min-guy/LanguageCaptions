"""Engine-side facade over the local AI models (Phase 4).

* Which model serves a role (asr / mt / llm / ocr): the user's selection, else the profile default.
* Where it runs (GPU / offload / CPU), from the A4.4 availability rules.
* ASR / MT / OCR go to the shared AI worker process (one CUDA context, §A12.4 M5).
* The LLM runs in its own `llama-server` process (see `app.ai.llama_server`).

Tests (and machines without models) can install overrides with `set_override(role, fn)`.
"""

from __future__ import annotations

import os
import site
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from app.ai.backend import Placement
from app.ai.registry import RegistryItem, get_registry

ROLES = ("asr", "mt", "llm", "ocr")


class ModelUnavailable(RuntimeError):
    """The model for a role is not installed / not runnable. `role` and `model_id` say which."""

    def __init__(self, role: str, model_id: str | None, why: str) -> None:
        super().__init__(why)
        self.role, self.model_id = role, model_id


_overrides: dict[str, Callable[..., Any]] = {}
_lock = threading.Lock()
_worker: Any = None


def set_override(role: str, fn: Callable[..., Any] | None) -> None:
    """Replace a role's implementation (tests / fakes). `None` removes it."""
    if fn is None:
        _overrides.pop(role, None)
    else:
        _overrides[role] = fn


def cuda_lib_dirs() -> list[str]:
    """CUDA 12 / cuDNN 9 libraries from the optional `gpu` pip wheels (§A12.4 M1)."""
    out: list[str] = []
    for base in [*site.getsitepackages(), site.getusersitepackages()]:
        lib = "bin" if os.name == "nt" else "lib"
        for sub in (f"nvidia/cublas/{lib}", f"nvidia/cudnn/{lib}", f"nvidia/cuda_runtime/{lib}"):
            p = Path(base) / sub
            if p.is_dir():
                out.append(str(p))
    return out


def setup_cuda_env() -> None:
    """Put the CUDA libraries from the nvidia pip wheels on LD_LIBRARY_PATH (Windows: PATH) for the worker."""
    dirs = cuda_lib_dirs()
    if dirs and os.name == "nt":
        os.environ["PATH"] = os.pathsep.join([*dirs, os.environ.get("PATH", "")])
    elif dirs:
        cur = os.environ.get("LD_LIBRARY_PATH", "")
        os.environ["LD_LIBRARY_PATH"] = ":".join([*dirs, *[c for c in cur.split(":") if c]])


def model_for(role: str) -> RegistryItem:
    """The registry item serving `role`; raises ModelUnavailable if none is installed/runnable."""
    from app.ai.availability import base_availability, choose_defaults
    from app.ai.hardware import get_profile
    from app.ai.state import selected_models

    reg = get_registry()
    hw = get_profile()
    model_id = selected_models().get(role) or choose_defaults(hw, reg).get(role)
    item = reg.get(model_id or "")
    if item is None:
        raise ModelUnavailable(role, model_id, f"No {role} model is configured for this device")
    if not item.is_installed():
        # fall back to any installed, runnable model of that role
        alt = [i for i in reg.by_kind(role) if i.is_installed()
               and base_availability(i.entry, hw, installed=True).status != "unavailable"]
        if not alt:
            raise ModelUnavailable(
                role, item.id,
                f"The {role.upper()} model '{item.entry.label or item.id}' is not downloaded yet "
                "(Settings → Models, or 'Download everything for offline')",
            )
        alt.sort(key=lambda i: -i.entry.quality)
        item = alt[0]
    return item


def placement_for(item: RegistryItem) -> Placement:
    """Where to run a model: GPU if it fits the VRAM budget, else CPU."""
    from app.ai.availability import base_availability
    from app.ai.hardware import get_profile

    av = base_availability(item.entry, get_profile(), installed=True)
    if av.status == "unavailable":
        raise ModelUnavailable(item.entry.kind, item.id, av.reason or "not runnable on this device")
    placement = str(av.placement or "")
    if placement in ("gpu", "full_gpu"):
        return Placement.GPU
    if placement in ("cpu_offload", "offload"):
        return Placement.OFFLOAD
    return Placement.CPU


def worker() -> Any:
    """The AI worker process (started on first use)."""
    global _worker
    with _lock:
        if _worker is None or not _worker.alive:
            from app.ai.availability import vram_budget_gb
            from app.ai.hardware import get_profile
            from app.ai.worker import WorkerClient

            setup_cuda_env()
            _worker = WorkerClient(vram_gb=vram_budget_gb(get_profile()))
            _worker.start()
        return _worker


def shutdown() -> None:
    """Stop the AI worker and llama-server."""
    global _worker
    with _lock:
        if _worker is not None:
            _worker.stop()
            _worker = None
    from app.ai import llama_server

    llama_server.stop()


# -- role entry points -------------------------------------------------------------------------
def transcribe(audio_path: str, lang: str | None, *, word_timestamps: bool = True,
               timeout: float = 4 * 3600) -> dict[str, Any]:
    """Batch ASR. Returns {"language", "segments": [{start, end, text, avg_logprob, words: [...]}]}"""
    if "asr" in _overrides:
        return dict(_overrides["asr"](audio_path, lang, word_timestamps=word_timestamps))
    item = model_for("asr")
    job = {"audio": audio_path, "lang": lang, "word_timestamps": word_timestamps}
    return dict(worker().run(item.entry, job, placement_for(item), timeout=timeout))


def translate(texts: list[str], src: str, tgt: str, *, timeout: float = 1800) -> list[str]:
    """Translate a list of texts from src to tgt with the MT model."""
    if "mt" in _overrides:
        return list(_overrides["mt"](texts, src, tgt))
    if not texts:
        return []
    item = model_for("mt")
    if item.entry.backend == "llamacpp":
        from app.ai.llm_tasks import llm_translate

        return llm_translate(texts, src, tgt)
    job = {"texts": texts, "src": src, "tgt": tgt}
    return list(worker().run(item.entry, job, placement_for(item), timeout=timeout))


_ocr_engine: Any = None
_ocr_lock = threading.Lock()


def ocr(image: bytes, lang: str | None = None, *, timeout: float = 30) -> list[dict[str, Any]]:
    """Burned-in subtitle OCR. RapidOCR runs on the CPU in-process (§A12.4 M8: cropped band at ~1 fps);
    its PP-OCR models ship with the package, so it works offline without a separate download."""
    if "ocr" in _overrides:
        return list(_overrides["ocr"](image, lang))
    global _ocr_engine
    from app.ai.backends.ocr import recognize

    with _ocr_lock:
        if _ocr_engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as e:
                raise ModelUnavailable("ocr", None, "RapidOCR is not installed") from e
            _ocr_engine = RapidOCR()
        return recognize(_ocr_engine, image)


def chat_stream(messages: list[dict[str, str]], *, max_tokens: int = 512,
                temperature: float = 0.3) -> Iterator[str]:
    """Stream LLM text pieces for a chat prompt."""
    if "llm" in _overrides:
        yield from _overrides["llm"](messages, max_tokens=max_tokens, temperature=temperature)
        return
    from app.ai import llama_server

    item = model_for("llm")
    server = llama_server.ensure(item, placement_for(item))
    yield from server.chat_stream(messages, max_tokens=max_tokens, temperature=temperature)


def chat_with(item: Any, messages: list[dict[str, str]], *, max_tokens: int = 512,
              temperature: float = 0.3) -> str:
    """Whole answer of a specific llama.cpp model (e.g. the MT model when it is an LLM)."""
    if "llm" in _overrides:
        return "".join(_overrides["llm"](messages, max_tokens=max_tokens, temperature=temperature))
    from app.ai import llama_server

    server = llama_server.ensure(item, placement_for(item))
    return "".join(server.chat_stream(messages, max_tokens=max_tokens, temperature=temperature))


def chat(messages: list[dict[str, str]], **kw: Any) -> str:
    """Non-streaming chat: the whole LLM answer as one string."""
    return "".join(chat_stream(messages, **kw))
