import pytest

from app.ai import EchoBackend, ModelBackend, Placement
from app.contracts import HardwareProfile, ModelRegistryEntry


def _spec() -> ModelRegistryEntry:
    return ModelRegistryEntry.model_validate(
        {
            "id": "echo",
            "kind": "llm",
            "backend": "none",
            "langs": ["en"],
            "requires": {"weightsGb": 4.7, "minVramGbFullGpu": 6, "cpuOffload": True},
            "quality": 3,
        }
    )


def _hw(vram: float | None) -> HardwareProfile:
    gpu = {"name": "g", "vramTotalGb": vram, "cudaUsable": True} if vram is not None else None
    return HardwareProfile.model_validate(
        {
            "machineId": "m",
            "gpu": gpu,
            "ramTotalGb": 16,
            "ramBudgetGb": 8,
            "cpuCores": 8,
            "diskFreeGb": 100,
            "profile": "mid",
        }
    )


def test_echo_backend_lifecycle() -> None:
    b = EchoBackend()
    assert isinstance(b, ModelBackend)
    with pytest.raises(RuntimeError):
        b.run("x")
    b.load(_spec(), Placement.GPU)
    assert b.run({"a": 1}) == {"a": 1}
    b.unload()
    assert not b.loaded
    assert b.calls == ["load:echo:gpu", "run", "unload"]


def test_estimate() -> None:
    b = EchoBackend()
    assert b.estimate(_spec(), _hw(8)).status == "full_gpu"
    assert b.estimate(_spec(), _hw(4)).placement == "cpu_offload"
    assert b.estimate(_spec(), _hw(None)).placement == "cpu"
