"""Engine-side facade over the local AI models (Phase 4).

* Which model serves a role (asr / mt / llm / ocr): the user's selection, else the profile default.
* Where it runs (GPU / offload / CPU), from the A4.4 availability rules.
* ASR / MT / OCR go to the shared AI worker process (one CUDA context, §A12.4 M5).
* The LLM runs in its own `llama-server` process (see `app.ai.llama_server`).

Tests (and machines without models) can install overrides with `set_override(role, fn)`.
"""

from __future__ import annotations

import contextvars
import logging
import os
import site
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.ai import remote
from app.ai.backend import Placement
from app.ai.registry import RegistryItem, get_registry

log = logging.getLogger(__name__)

ROLES = ("asr", "mt", "llm", "ocr")


class ModelUnavailable(RuntimeError):
    """The model for a role is not installed / not runnable. `role` and `model_id` say which."""

    def __init__(self, role: str, model_id: str | None, why: str) -> None:
        super().__init__(why)
        self.role, self.model_id = role, model_id


_overrides: dict[str, Callable[..., Any]] = {}
_lock = threading.Lock()
_worker: Any = None


def has_override(role: str) -> bool:
    return role in _overrides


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


_best = contextvars.ContextVar("lla_best_quality", default=False)


@contextmanager
def best_quality() -> Iterator[None]:
    """Within this block, speech-to-text and translation use the strongest installed model of the chosen kind
    that still runs fully on the GPU (work nobody waits on, like Translate ahead; live subtitles keep the
    selected models, which are picked to fit the GPU together)."""
    token = _best.set(True)
    try:
        yield
    finally:
        _best.reset(token)


def _stronger(role: str, item: RegistryItem) -> RegistryItem:
    from app.ai.availability import base_availability
    from app.ai.hardware import get_profile

    hw = get_profile()
    better = [i for i in get_registry().by_kind(role)
              if i.entry.backend == item.entry.backend and i.entry.quality > item.entry.quality and i.is_installed()
              and base_availability(i.entry, hw, installed=True).status == "full_gpu"]
    better.sort(key=lambda i: (-i.entry.quality, i.entry.requires.weightsGb))
    return better[0] if better else item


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
    if _best.get() and role in ("asr", "mt"):
        item = _stronger(role, item)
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
    if (w := remote.for_role("asr")) is not None:  # 8B: the paired computer on the LAN
        try:
            return w.transcribe(audio_path, lang, word_timestamps, timeout)
        except remote.RemoteError as e:
            log.warning("speech recognition on this computer instead: %s", e)
    item = model_for("asr")
    job = {"audio": audio_path, "lang": lang, "word_timestamps": word_timestamps}
    return dict(worker().run(item.entry, job, placement_for(item), timeout=timeout))


def translate(texts: list[str], src: str, tgt: str, *, timeout: float = 1800) -> list[str]:
    """Translate a list of texts from src to tgt with the MT model."""
    if "mt" in _overrides:
        return list(_overrides["mt"](texts, src, tgt))
    if not texts:
        return []
    if (w := remote.for_role("mt")) is not None:
        try:
            return w.translate(texts, src, tgt, timeout)
        except remote.RemoteError as e:
            log.warning("translation on this computer instead: %s", e)
    item = model_for("mt")
    if item.entry.backend == "llamacpp":
        from app.ai.llm_tasks import llm_translate

        return llm_translate(texts, src, tgt)
    job = {"texts": texts, "src": src, "tgt": tgt}
    return list(worker().run(item.entry, job, placement_for(item), timeout=timeout))


_ocr_engines: dict[str, Any] = {}
_ocr_lock = threading.Lock()
BUNDLED_OCR = "ocr-rapidocr-ppocrv4-ch"  # the PP-OCRv4 models inside the rapidocr package (Chinese + English)


def _ocr_candidates(lang: str | None) -> list[RegistryItem]:
    items = [i for i in get_registry().by_kind("ocr") if i.id != BUNDLED_OCR and lang in (i.entry.langs or [])]
    return sorted(items, key=lambda i: -i.entry.quality)


def ocr_model_for(lang: str | None) -> RegistryItem | None:
    """The best installed recognizer for the subtitle language (None: the bundled Chinese/English one)."""
    return next((i for i in _ocr_candidates(lang) if i.is_installed()), None)


def missing_ocr_model(lang: str | None) -> str | None:
    """A better recognizer for `lang` that is not installed yet (to download), else None."""
    if ocr_model_for(lang) is not None:
        return None
    return next((i.id for i in _ocr_candidates(lang)), None)


def ocr(image: bytes, lang: str | None = None, *, timeout: float = 30) -> list[dict[str, Any]]:
    """Burned-in subtitle OCR. RapidOCR runs on the CPU in-process (§A12.4 M8: cropped band at ~1 fps). The
    text recognizer is chosen by subtitle language (PP-OCRv5: Chinese/Japanese, Korean, Cyrillic, Latin); the
    detector and the Chinese/English fallback recognizer ship with the package, so it works offline."""
    if "ocr" in _overrides:
        return list(_overrides["ocr"](image, lang))
    from app.ai.backends.ocr import recognize

    item = ocr_model_for(lang)
    key = item.id if item else BUNDLED_OCR
    with _ocr_lock:
        engine = _ocr_engines.get(key)
        if engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as e:
                raise ModelUnavailable("ocr", None, "RapidOCR is not installed") from e
            if item and item.options.get("recognizer") == "vietocr":
                from app.ai.backends.vietocr import VietOcr

                engine = _ocr_engines[key] = (RapidOCR(), VietOcr(item.local_dir()))
            else:
                kw = ({"rec_model_path": str(item.local_path("rec.onnx")),
                       "rec_keys_path": str(item.local_path("dict.txt"))} if item else {})
                engine = _ocr_engines[key] = (RapidOCR(**kw), None)
        detector, line_reader = engine
        return recognize(detector, image, lang, line_reader)


def chat_stream(messages: list[dict[str, str]], *, max_tokens: int = 512,
                temperature: float = 0.3, here: bool = False) -> Iterator[str]:
    """Stream LLM text pieces for a chat prompt (`here`: on this computer, never on the paired worker)."""
    if "llm" in _overrides:
        yield from _overrides["llm"](messages, max_tokens=max_tokens, temperature=temperature)
        return
    if not here and (w := remote.for_role("llm")) is not None:
        started = False
        try:
            for piece in w.chat_stream(messages, max_tokens, temperature):
                started = True
                yield piece
            return
        except remote.RemoteError as e:
            if started:
                raise
            log.warning("LLM on this computer instead: %s", e)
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
