"""Echo backend for tests: returns the job unchanged; estimate uses a simple VRAM/RAM rule."""

from __future__ import annotations

from typing import Any, Literal

from app.contracts import HardwareProfile, ModelAvailability, ModelRegistryEntry

from .backend import BaseModelBackend, Placement


class EchoBackend(BaseModelBackend):
    """Test backend: echoes its input; lets the scheduler be tested without real models."""
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    def _load(self, spec: ModelRegistryEntry, placement: Placement) -> None:
        self.calls.append(f"load:{spec.id}:{placement.value}")

    def _unload(self) -> None:
        self.calls.append("unload")

    def _run(self, job: Any) -> Any:
        self.calls.append("run")
        return job

    def estimate(self, spec: ModelRegistryEntry, hw: HardwareProfile) -> ModelAvailability:
        req = spec.requires
        vram = hw.gpu.vramTotalGb if hw.gpu and hw.gpu.cudaUsable else 0.0
        if req.minVramGbFullGpu is not None and vram >= req.minVramGbFullGpu:
            return ModelAvailability(status="full_gpu", recommended=True, placement="gpu")
        if hw.ramBudgetGb >= req.weightsGb:
            placement: Literal["cpu_offload", "cpu"] = (
                "cpu_offload" if req.cpuOffload and vram > 0 else "cpu"
            )
            return ModelAvailability(status="slower", recommended=False, placement=placement)
        return ModelAvailability(
            status="unavailable", recommended=False, placement="none", reason="not enough memory"
        )
