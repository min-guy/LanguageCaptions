# ruff: noqa: BLE001  (probing/IO boundaries must never raise)
"""GPUScheduler: keeps loaded models within the VRAM budget, evicting least-recently-used (A4.4).

Accounting uses NVML-measured deltas when a VRAM probe is available (free VRAM before/after load),
falling back to the registry estimate (weights + KV cache). A load also has to fit the *actual* free
VRAM reported by the probe, so memory used by other processes (browser, desktop) is respected.
Models that are in use (``with scheduler.use(id)``) are never evicted.
"""

from __future__ import annotations

import importlib
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.contracts import ModelRegistryEntry

from .backend import ModelBackend, Placement
from .hardware import VRAM_RESERVE_GB

log = logging.getLogger(__name__)


class InsufficientVram(RuntimeError):
    """A model doesn't fit the free VRAM even after evicting idle models."""


class VramProbe(Protocol):
    """Anything that can report free VRAM in GB."""
    def free_gb(self) -> float: ...


class NvmlVramProbe:
    """Free VRAM of GPU ``index`` via NVML. ``available`` is False without NVML/NVIDIA."""

    def __init__(self, index: int = 0) -> None:
        self._h: Any = None
        self._nvml: Any = None
        try:
            pynvml = importlib.import_module("pynvml")

            pynvml.nvmlInit()
            self._h = pynvml.nvmlDeviceGetHandleByIndex(index)
            self._nvml = pynvml
        except Exception as e:
            log.debug("NVML probe unavailable: %s", e)

    @property
    def available(self) -> bool:
        return self._h is not None

    def free_gb(self) -> float:
        nv = self._nvml
        assert nv is not None
        return float(nv.nvmlDeviceGetMemoryInfo(self._h).free) / 1024**3


def estimate_vram_gb(spec: ModelRegistryEntry, placement: Placement, budget_gb: float) -> float:
    """Expected VRAM use of a model for a placement (0 on CPU)."""
    if placement == Placement.CPU:
        return 0.0
    need = spec.requires.weightsGb + (spec.requires.kvGbPer4kCtx or 0.0)
    if placement == Placement.OFFLOAD:
        return min(need, budget_gb)
    return need


@dataclass
class Loaded:
    """A loaded model with its backend, VRAM charge and last use."""
    spec: ModelRegistryEntry
    backend: ModelBackend
    placement: Placement
    vram_gb: float
    measured: bool
    last_used: float = field(default_factory=time.monotonic)
    in_use: int = 0


BackendFactory = Callable[[ModelRegistryEntry], ModelBackend]


class GPUScheduler:
    """Loads models on demand and evicts least-recently-used ones to stay within the VRAM budget."""
    def __init__(
        self,
        total_vram_gb: float,
        *,
        reserve_gb: float = VRAM_RESERVE_GB,
        probe: VramProbe | None = None,
        backend_factory: BackendFactory | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.budget_gb = max(0.0, total_vram_gb - reserve_gb)
        self.reserve_gb = reserve_gb
        self.probe = probe
        self.factory = backend_factory
        self._clock = clock
        self._loaded: OrderedDict[str, Loaded] = OrderedDict()
        self._lock = threading.RLock()

    # -- accounting
    @property
    def used_gb(self) -> float:
        with self._lock:
            return round(sum(m.vram_gb for m in self._loaded.values()), 3)

    @property
    def loaded_ids(self) -> list[str]:
        with self._lock:
            return list(self._loaded)

    def snapshot(self) -> list[dict[str, object]]:
        with self._lock:
            return [{"id": k, "placement": m.placement.value, "vramGb": round(m.vram_gb, 3),
                     "measured": m.measured, "inUse": m.in_use} for k, m in self._loaded.items()]

    def _fits(self, need: float) -> bool:
        if need <= 0:
            return True
        if need > self.budget_gb - self.used_gb + 1e-6:
            return False
        if self.probe is not None:
            return need <= self.probe.free_gb() - self.reserve_gb + 1e-6
        return True

    def _evict_lru(self) -> bool:
        for mid, m in self._loaded.items():  # OrderedDict: oldest first
            if m.in_use == 0:
                self._unload(mid)
                return True
        return False

    def _unload(self, model_id: str) -> None:
        m = self._loaded.pop(model_id)
        try:
            m.backend.unload()
        except Exception:
            log.exception("unload of %s failed", model_id)
        log.info("evicted %s (%.2f GB)", model_id, m.vram_gb)

    # -- public API
    def ensure_loaded(
        self,
        spec: ModelRegistryEntry,
        placement: Placement = Placement.GPU,
        *,
        backend: ModelBackend | None = None,
        vram_gb: float | None = None,
    ) -> ModelBackend:
        with self._lock:
            cur = self._loaded.get(spec.id)
            if cur is not None and cur.placement == placement:
                self._touch(spec.id)
                return cur.backend
            if cur is not None:
                if cur.in_use:
                    raise InsufficientVram(f"{spec.id} is in use with another placement")
                self._unload(spec.id)

            need = vram_gb if vram_gb is not None else estimate_vram_gb(
                spec, placement, self.budget_gb)
            while not self._fits(need):
                if not self._evict_lru():
                    raise InsufficientVram(
                        f"{spec.id} needs {need:.1f} GB VRAM; budget {self.budget_gb:.1f} GB, "
                        f"{self.used_gb:.1f} GB held by models in use")
            if backend is None:
                if self.factory is None:
                    raise RuntimeError("no backend or backend_factory given")
                backend = self.factory(spec)

            before = self.probe.free_gb() if self.probe and need > 0 else None
            backend.load(spec, placement)
            measured, used = False, need
            if before is not None and self.probe is not None:
                delta = before - self.probe.free_gb()
                if delta > 0.05:
                    measured, used = True, delta
            self._loaded[spec.id] = Loaded(spec, backend, placement, used, measured,
                                           last_used=self._clock())
            return backend

    def _touch(self, model_id: str) -> None:
        self._loaded[model_id].last_used = self._clock()
        self._loaded.move_to_end(model_id)

    @contextmanager
    def use(
        self,
        spec: ModelRegistryEntry,
        placement: Placement = Placement.GPU,
        *,
        backend: ModelBackend | None = None,
        vram_gb: float | None = None,
    ) -> Iterator[ModelBackend]:
        """Load (if needed), pin against eviction for the duration of the block, mark as most recent."""
        with self._lock:
            b = self.ensure_loaded(spec, placement, backend=backend, vram_gb=vram_gb)
            self._loaded[spec.id].in_use += 1
        try:
            yield b
        finally:
            with self._lock:
                m = self._loaded.get(spec.id)
                if m is not None:
                    m.in_use -= 1
                    self._touch(spec.id)

    def unload(self, model_id: str) -> bool:
        with self._lock:
            if model_id in self._loaded and self._loaded[model_id].in_use == 0:
                self._unload(model_id)
                return True
            return False

    def unload_all(self) -> None:
        with self._lock:
            for mid in list(self._loaded):
                self._unload(mid)
