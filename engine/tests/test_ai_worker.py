import pytest

from app.ai.backends import discover_backends
from app.ai.worker import WorkerClient, WorkerError
from app.contracts import ModelRegistryEntry

SPEC = ModelRegistryEntry.model_validate({
    "id": "echo", "kind": "llm", "backend": "none", "langs": ["en"], "quality": 3,
    "requires": {"weightsGb": 1.0}})


def test_discovery_finds_echo() -> None:
    assert "none" in discover_backends()


def test_worker_process_roundtrip() -> None:
    w = WorkerClient(vram_gb=4.0)
    w.start()
    try:
        assert w.call("ping") == "pong"
        assert "none" in w.call("backends")["backends"]
        assert w.run(SPEC, {"hello": 1}) == {"hello": 1}
        st = w.call("status")
        assert st["loaded"][0]["id"] == "echo"
        with pytest.raises(WorkerError):
            w.call("bogus")
    finally:
        w.stop()
    assert not w.alive
