"""8B: a `--worker` engine on another computer does ASR/MT/LLM for this one."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from app.ai import remote, runtime
from app.api.common import make_test_client
from app.net import gateway, lan_addresses


@pytest.fixture
def worker(tmp_path: Path) -> Iterator[tuple[str, Any]]:
    """A worker-mode engine on 127.0.0.1 (in this process, so its models are the test fakes)."""
    _, app = make_test_client(tmp_path / "worker", worker_mode=True)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}", app
    server.should_exit = True
    t.join(5)
    remote.configure(None)


def test_worker_serves_only_compute(tmp_path: Path) -> None:
    client, _ = make_test_client(tmp_path / "w", worker_mode=True)
    with client:
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/media").status_code == 404  # no library on a worker
        assert client.get("/api/v1/worker/info", headers={"Host": "192.168.1.20:8765"}).status_code == 200
        assert client.get("/api/v1/worker/info", headers={"Authorization": ""}).status_code == 401
    normal, _ = make_test_client(tmp_path / "n")
    with normal:
        assert normal.get("/api/v1/health", headers={"Host": "192.168.1.20:8765"}).status_code in (400, 403, 421)


def test_pair_translate_chat_and_fall_back(worker: tuple[str, Any], tmp_path: Path) -> None:
    url, wapp = worker
    runtime.set_override("mt", lambda texts, src, tgt: [f"{tgt}:{t}" for t in texts])
    runtime.set_override("llm", lambda messages, **kw: iter(["Hel", "lo"]))
    try:
        code = wapp.state.engine.auth.code
        w = remote.pair(url, code)
        assert w.token and w.url == url
        assert w.translate(["안녕"], "ko", "en", 10) == ["en:안녕"]
        assert "".join(w.chat_stream([{"role": "user", "content": "hi"}], 16, 0.1)) == "Hello"
        with pytest.raises(remote.RemoteError):
            remote.pair(url, "000000" if code != "000000" else "111111")

        # this engine: pair through its API, then work goes to the worker while it answers
        client, _ = make_test_client(tmp_path / "main")
        with client:
            r = client.post("/api/v1/remote-worker/pair", json={"url": url, "code": wapp.state.engine.auth.code, "roles": ["mt"]})
            assert r.status_code == 200, r.text
            assert r.json()["roles"] == ["mt"] and r.json()["reachable"] and "models" in r.json()["info"]
            assert client.get("/api/v1/remote-worker").json()["url"] == url
            assert client.post("/api/v1/remote-worker/pair", json={"url": "http://8.8.8.8:1", "code": "1"}).status_code == 422
            assert client.put("/api/v1/remote-worker", json={"roles": ["mt", "bogus"]}).json()["roles"] == ["mt"]
            assert remote.for_role("mt") is not None and remote.for_role("asr") is None
            with remote.local_only():
                assert remote.for_role("mt") is None
            assert client.delete("/api/v1/remote-worker").json() == {"paired": False, "roles": [], "url": None,
                                                                      "reachable": None, "info": None, "error": None}
            assert remote.current() is None
    finally:
        runtime.set_override("mt", None)
        runtime.set_override("llm", None)


def test_runtime_uses_worker_then_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Down:
        def translate(self, *a: Any) -> list[str]:
            calls.append("remote")
            raise remote.RemoteError("off")

    class Up:
        def translate(self, texts: list[str], *a: Any) -> list[str]:
            calls.append("remote")
            return [t.upper() for t in texts]

    monkeypatch.setattr(remote, "for_role", lambda role: Up())
    assert runtime.translate(["hi"], "en", "de") == ["HI"]
    monkeypatch.setattr(remote, "for_role", lambda role: Down())
    with pytest.raises(runtime.ModelUnavailable):  # fell back to this computer, which has no MT model here
        runtime.translate(["hi"], "en", "de")
    assert calls == ["remote", "remote"]


def test_only_this_network() -> None:
    assert "127.0.0.1" in lan_addresses("127.0.0.1")
    with pytest.raises(ValueError):
        lan_addresses("8.8.8.8")
    with pytest.raises(ValueError):
        remote.configure(remote.Worker(url="http://8.8.8.8:8765", token="x"))
    with pytest.raises(ValueError):
        remote._validated("ftp://192.168.1.2")
    remote.configure(None)
    assert gateway.lan_hosts == set()
