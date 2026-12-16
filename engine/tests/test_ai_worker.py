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
    # Not the real GPU's free memory: the roundtrip must not depend on what else uses this machine's GPU.
    w = WorkerClient(vram_gb=4.0, measure_free_vram=False)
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
        engine.kill()  # SIGKILL / TerminateProcess: no clean shutdown
        engine.wait()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if _gone(worker):
                return
            time.sleep(0.2)
        os.kill(worker, signal.SIGTERM)
        raise AssertionError("worker outlived its engine")
    finally:
        if engine.poll() is None:
            engine.kill()


def test_model_server_child_exits_with_its_engine(tmp_path) -> None:
    """llama-server is started with spawn_tied: killing the engine must end it (it holds GPU memory)."""
    import os
    import signal
    import subprocess
    import sys
    import time

    pidfile = tmp_path / "child.pid"
    script = (
        "import threading, time\nfrom app.ai.llama_server import spawn_tied\n"
        "box = []\n"
        "t = threading.Thread(target=lambda: box.append(spawn_tied([__import__('sys').executable, '-c', "
        "'import time; time.sleep(600)'])))\n"
        "t.start(); t.join()  # the starting thread ends: the child must survive that\n"
        "time.sleep(1)\nassert box[0].poll() is None\n"
        f"open({str(pidfile)!r}, 'w').write(str(box[0].pid))\n"
        "time.sleep(600)\n")
    engine = subprocess.Popen([sys.executable, "-c", script])
    try:
        deadline = time.monotonic() + 60
        while not pidfile.exists() or not pidfile.read_text():
            assert engine.poll() is None, "child died when its starting thread ended"
            assert time.monotonic() < deadline, "child did not start"
            time.sleep(0.1)
        child = int(pidfile.read_text())
        engine.kill()
        engine.wait()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if _gone(child):
                return
            time.sleep(0.2)
        os.kill(child, signal.SIGTERM)
        raise AssertionError("model server outlived its engine")
    finally:
        if engine.poll() is None:
            engine.kill()


def _gone(pid: int) -> bool:
    """Whether a process no longer runs (Windows: not in the task list)."""
    import os
    import subprocess
    import sys

    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], check=False, capture_output=True, text=True).stdout
        return str(pid) not in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False
