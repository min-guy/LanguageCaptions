"""ModelBackend interface (PRODUCTION_PLAN A4.3)."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from app.contracts import HardwareProfile, ModelAvailability, ModelRegistryEntry

log = logging.getLogger("lla.ai")


class Placement(StrEnum):
    """Where a model runs: GPU, CPU, or split between them."""
    GPU = "gpu"
    CPU = "cpu"
    OFFLOAD = "offload"


@runtime_checkable
class ModelBackend(Protocol):
    """Interface every AI backend plug-in implements (load/unload/run/estimate)."""
    def load(self, spec: ModelRegistryEntry, placement: Placement) -> None: ...
    def unload(self) -> None: ...
    def run(self, job: Any) -> Any: ...
    def estimate(self, spec: ModelRegistryEntry, hw: HardwareProfile) -> ModelAvailability: ...


_CUDA_MISSING = ("libcublas", "libcudnn", "libcudart", "cuda driver", "no cuda", "cuda failed", "cuda error")


def cuda_unavailable(exc: BaseException) -> bool:
    """True when an error means the CUDA runtime libraries/driver are missing, not a model problem."""
    msg = str(exc).lower()
    return any(k in msg for k in _CUDA_MISSING)


class BaseModelBackend(ABC):
    """Tracks loaded state; subclasses implement the actual work.

    A model placed on the GPU falls back to the CPU (once, logged) when the CUDA libraries it needs
    are missing, e.g. ctranslate2 without libcublas.so.12, so features keep working, only slower.
    """

    def __init__(self) -> None:
        self.spec: ModelRegistryEntry | None = None
        self.placement: Placement | None = None

    @property
    def loaded(self) -> bool:
        return self.spec is not None

    def load(self, spec: ModelRegistryEntry, placement: Placement) -> None:
        if self.loaded:
            self.unload()
        try:
            self._load(spec, placement)
        except Exception as e:
            if placement == Placement.CPU or not cuda_unavailable(e):
                raise
            log.warning("%s: GPU unavailable (%s); using the CPU", spec.id, e)
            placement = Placement.CPU
            self._load(spec, placement)
        self.spec, self.placement = spec, placement

    def unload(self) -> None:
        if self.loaded:
            self._unload()
        self.spec, self.placement = None, None

    def run(self, job: Any) -> Any:
        if not self.loaded:
            raise RuntimeError("model not loaded")
        try:
            return self._run(job)
        except Exception as e:
            spec = self.spec
            if spec is None or self.placement == Placement.CPU or not cuda_unavailable(e):
                raise
            log.warning("%s: GPU unavailable (%s); reloading on the CPU", spec.id, e)
            self.unload()
            self.load(spec, Placement.CPU)
            return self._run(job)

    @abstractmethod
    def _load(self, spec: ModelRegistryEntry, placement: Placement) -> None: ...
    @abstractmethod
    def _unload(self) -> None: ...
    @abstractmethod
    def _run(self, job: Any) -> Any: ...
    @abstractmethod
    def estimate(self, spec: ModelRegistryEntry, hw: HardwareProfile) -> ModelAvailability: ...
