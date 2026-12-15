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


def test_worker_exits_when_its_engine_is_killed(tmp_path) -> None:
    """A killed engine (crash, SIGKILL) must not leave its worker behind holding GPU memory."""
    import os
    import signal
    import subprocess
    import sys
    import time

    pidfile = tmp_path / "worker.pid"
    script = (
        "import time\nfrom app.ai.worker import WorkerClient\n"
        "w = WorkerClient(vram_gb=0.0); w.start(); assert w.call('ping') == 'pong'\n"
        f"open({str(pidfile)!r}, 'w').write(str(w._proc.pid))\n"
        "time.sleep(600)\n")
    engine = subprocess.Popen([sys.executable, "-c", script])
    try:
        deadline = time.monotonic() + 60
        while not pidfile.exists() or not pidfile.read_text():
            assert time.monotonic() < deadline, "worker did not start"
            time.sleep(0.1)
        worker = int(pidfile.read_text())
        engine.send_signal(signal.SIGKILL)
        engine.wait()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                os.kill(worker, 0)
            except ProcessLookupError:
                return
            time.sleep(0.2)
        os.kill(worker, signal.SIGKILL)
        raise AssertionError("worker outlived its engine")
    finally:
        if engine.poll() is None:
            engine.kill()
