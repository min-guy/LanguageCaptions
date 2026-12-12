import pytest

from app.ai import EchoBackend, Placement
from app.ai.scheduler import GPUScheduler, InsufficientVram
from app.contracts import ModelRegistryEntry


def spec(mid: str, gb: float, kv: float = 0.0) -> ModelRegistryEntry:
    return ModelRegistryEntry.model_validate({
        "id": mid, "kind": "llm", "backend": "none", "langs": ["en"], "quality": 3,
        "requires": {"weightsGb": gb, "kvGbPer4kCtx": kv}})


class FakeProbe:
    """Pretend GPU: backends 'allocate' by registering a size here."""

    def __init__(self, total: float) -> None:
        self.total, self.used = total, 0.0

    def free_gb(self) -> float:
        return self.total - self.used


class FakeBackend(EchoBackend):
    def __init__(self, probe: FakeProbe, actual: float) -> None:
        super().__init__()
        self.probe, self.actual = probe, actual

    def _load(self, s: ModelRegistryEntry, p: Placement) -> None:
        super()._load(s, p)
        self.probe.used += self.actual

    def _unload(self) -> None:
        super()._unload()
        self.probe.used -= self.actual


def test_lru_eviction() -> None:
    s = GPUScheduler(4.0)  # budget 3.5
    a, b, c = EchoBackend(), EchoBackend(), EchoBackend()
    s.ensure_loaded(spec("a", 1.5), backend=a)
    s.ensure_loaded(spec("b", 1.5), backend=b)
    s.ensure_loaded(spec("a", 1.5))  # touch a -> b is LRU
    s.ensure_loaded(spec("c", 1.5), backend=c)
    assert s.loaded_ids == ["a", "c"] and "unload" in b.calls and "unload" not in a.calls


def test_multiple_stay_loaded_on_big_gpu() -> None:
    s = GPUScheduler(24.0)
    for i in range(4):
        s.ensure_loaded(spec(f"m{i}", 5.0), backend=EchoBackend())
    assert len(s.loaded_ids) == 4


def test_in_use_not_evicted_and_overflow() -> None:
    s = GPUScheduler(4.0)
    with s.use(spec("a", 2.5), backend=EchoBackend()), pytest.raises(InsufficientVram):
        s.ensure_loaded(spec("b", 1.2), backend=EchoBackend())
    s.ensure_loaded(spec("b", 1.2), backend=EchoBackend())
    assert s.loaded_ids == ["b"]


def test_too_big_raises_after_evicting() -> None:
    s = GPUScheduler(4.0)
    s.ensure_loaded(spec("a", 1.0), backend=EchoBackend())
    with pytest.raises(InsufficientVram):
        s.ensure_loaded(spec("huge", 9.0), backend=EchoBackend())


def test_cpu_placement_costs_no_vram() -> None:
    s = GPUScheduler(4.0)
    s.ensure_loaded(spec("c", 9.0), Placement.CPU, backend=EchoBackend())
    assert s.used_gb == 0


def test_nvml_measured_accounting_and_external_usage() -> None:
    probe = FakeProbe(4.0)
    s = GPUScheduler(4.0, probe=probe)
    s.ensure_loaded(spec("a", 1.0), backend=FakeBackend(probe, 2.0))  # estimate 1.0, real 2.0
    assert s.snapshot()[0]["measured"] is True and s.used_gb == pytest.approx(2.0)
    probe.used += 1.0  # another process (browser) grabs 1 GB
    s.ensure_loaded(spec("b", 1.0), backend=FakeBackend(probe, 1.0))  # free 1.0 - 0.5 < 1.0 -> evict a
    assert s.loaded_ids == ["b"]


def test_factory_and_unload_all() -> None:
    s = GPUScheduler(8.0, backend_factory=lambda sp: EchoBackend())
    s.ensure_loaded(spec("x", 1.0))
    s.unload_all()
    assert s.loaded_ids == []
