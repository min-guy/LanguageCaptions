"""ModelBackend interface (PRODUCTION_PLAN A4.3)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from app.contracts import HardwareProfile, ModelAvailability, ModelRegistryEntry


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


class BaseModelBackend(ABC):
    """Tracks loaded state; subclasses implement the actual work."""

    def __init__(self) -> None:
        self.spec: ModelRegistryEntry | None = None
        self.placement: Placement | None = None

    @property
    def loaded(self) -> bool:
        return self.spec is not None

    def load(self, spec: ModelRegistryEntry, placement: Placement) -> None:
        if self.loaded:
            self.unload()
        self._load(spec, placement)
        self.spec, self.placement = spec, placement

    def unload(self) -> None:
        if self.loaded:
            self._unload()
        self.spec, self.placement = None, None

    def run(self, job: Any) -> Any:
        if not self.loaded:
            raise RuntimeError("model not loaded")
        return self._run(job)

    @abstractmethod
    def _load(self, spec: ModelRegistryEntry, placement: Placement) -> None: ...
    @abstractmethod
    def _unload(self) -> None: ...
    @abstractmethod
    def _run(self, job: Any) -> Any: ...
    @abstractmethod
    def estimate(self, spec: ModelRegistryEntry, hw: HardwareProfile) -> ModelAvailability: ...
