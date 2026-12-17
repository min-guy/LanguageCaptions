"""llama-server installed by the engine itself (app/ai/llama_install.py): no download or real binary in tests."""

from __future__ import annotations

import io
import json
import re
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest

from app.ai import downloader, llama_install, llama_server

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake server is a shell script")


def _fake_release(dest: Path, *, starts: bool) -> None:
    """A release archive like llama.cpp's: `llama-<build>/llama-server` next to its libraries."""
    script = f"#!/bin/sh\necho 'version: {llama_install.BUILD}'\nexit {0 if starts else 1}\n".encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, data, mode in ((f"llama-{llama_install.BUILD}/llama-server", script, 0o755),
                                 (f"llama-{llama_install.BUILD}/libllama.so", b"lib", 0o644)):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            t.addfile(info, io.BytesIO(data))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(buf.getvalue())


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(llama_install, "models_dir", lambda: tmp_path / "models")
    monkeypatch.setattr(llama_install, "platform_key", lambda: ("linux", "x86_64"))
    monkeypatch.setattr(llama_install, "has_vulkan", lambda: True)
    monkeypatch.setattr(llama_install, "user_binary", lambda: None)
    state: dict[str, Any] = {"downloads": [], "broken": set()}

    def download_file(url: str, dest: Path, *, sha256: str | None = None, **kw: Any) -> Path:
        state["downloads"].append((url.rsplit("/", 1)[-1], sha256))
        _fake_release(dest, starts=not any(b in url for b in state["broken"]))
        return dest
    monkeypatch.setattr(downloader, "download_file", download_file)
    return state


def test_installs_the_vulkan_build_and_remembers_it(env: dict[str, Any]) -> None:
    steps: list[str] = []
    exe = llama_install.install(lambda f, m: steps.append(m))
    assert env["downloads"] == [(f"llama-{llama_install.BUILD}-bin-ubuntu-vulkan-x64.tar.gz",
                                 llama_install.ASSETS[("linux", "x86_64")][0][2])]  # checked against the pinned sha256
    assert exe.is_file() and exe.name == "llama-server" and exe.parent.name == f"llama-{llama_install.BUILD}"
    assert json.loads((llama_install.install_dir() / "installed.json").read_text())["flavor"] == "vulkan"
    assert llama_install.installed_binary() == exe and not llama_install.needed()
    assert any("Downloading" in s for s in steps) and steps[-1] == "Translation runtime installed"
    llama_install.install()  # already there: nothing downloaded again
    assert len(env["downloads"]) == 1


def test_a_vulkan_build_that_does_not_start_falls_back_to_the_cpu_build(env: dict[str, Any]) -> None:
    env["broken"].add("vulkan")
    llama_install.install()
    assert [d[0] for d in env["downloads"]] == [f"llama-{llama_install.BUILD}-bin-ubuntu-vulkan-x64.tar.gz",
                                                f"llama-{llama_install.BUILD}-bin-ubuntu-x64.tar.gz"]
    assert json.loads((llama_install.install_dir() / "installed.json").read_text())["flavor"] == "cpu"
    assert not list(llama_install.install_dir().parent.glob(".*.tmp"))  # the failed attempt is cleaned up


def test_no_vulkan_loader_goes_straight_to_the_cpu_build(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llama_install, "has_vulkan", lambda: False)
    llama_install.install()
    assert [d[0] for d in env["downloads"]] == [f"llama-{llama_install.BUILD}-bin-ubuntu-x64.tar.gz"]


def test_every_build_failing_says_why(env: dict[str, Any]) -> None:
    env["broken"].update({"vulkan", "ubuntu-x64"})
    with pytest.raises(llama_install.InstallError, match="vulkan: .*doesn't start.*cpu: "):
        llama_install.install()
    assert llama_install.installed_binary() is None


def test_unsupported_computer(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llama_install, "platform_key", lambda: ("freebsd", "riscv64"))
    with pytest.raises(llama_install.InstallError, match="no prebuilt llama-server for freebsd/riscv64"):
        llama_install.install()


def test_the_users_own_llama_server_wins(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    llama_install.install()
    monkeypatch.setattr(llama_install, "user_binary", lambda: "/opt/llama/llama-server")
    assert llama_server.binary() == "/opt/llama/llama-server"


def test_the_server_installs_it_when_missing(env: dict[str, Any]) -> None:
    with pytest.raises(llama_server.LlamaServerError, match="isn't installed yet"):
        llama_server.binary()
    assert llama_server.binary(install=True).endswith("llama-server")


def test_a_llamacpp_model_download_brings_the_server(env: dict[str, Any]) -> None:
    from app.ai.downloads import after_download

    class Item:
        def __init__(self, backend: str) -> None:
            self.entry = type("E", (), {"backend": backend})()
    after_download(Item("faster_whisper"))
    assert env["downloads"] == []
    after_download(Item("llamacpp"))
    assert len(env["downloads"]) == 1 and not llama_install.needed()


def test_pinned_builds_are_complete() -> None:
    for (osname, _arch), opts in llama_install.ASSETS.items():
        assert opts, osname
        for flavor, name, sha in opts:
            assert llama_install.BUILD in name and re.fullmatch(r"[0-9a-f]{64}", sha), name
            assert flavor in ("vulkan", "cpu", "metal")
            assert "cuda" not in name  # CUDA builds need a separate 500 MB+ runtime
