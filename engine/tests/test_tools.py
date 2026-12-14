"""External tool status (ffmpeg, llama-server, Java)."""

import os
from pathlib import Path

import pytest

from app import tools
from app.api.common import make_test_client


def _fake_tool(d: Path, name: str, out: str) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        p = d / f"{name}.cmd"
        p.write_text(f"@echo {out}\r\n", encoding="utf-8")
    else:
        p = d / name
        p.write_text(f"#!/bin/sh\necho '{out}' >&2\n", encoding="utf-8")
        p.chmod(0o755)
    return p


def test_missing_tools_get_hints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.delenv("LLA_LLAMA_SERVER", raising=False)
    st = {t.id: t for t in tools.status()}
    assert set(st) == {"ffmpeg", "llama-server", "java"}
    assert all(not t.found and t.installHint for t in st.values())
    assert st["ffmpeg"].required and not st["java"].required


@pytest.mark.skipif(os.name == "nt", reason="uses a POSIX shell script as a fake binary")
def test_found_bundled_java_and_llama(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bundle = tmp_path / "bin"
    _fake_tool(bundle / "jre" / "bin", "java", 'openjdk version "21.0.5" 2024-10-15')
    _fake_tool(bundle, "llama-server", "version: 4500 (abc123)")
    monkeypatch.setenv("JAVA_HOME", str(bundle / "jre"))
    monkeypatch.setenv("PATH", str(bundle))
    monkeypatch.setenv("LLA_BUNDLE_BIN", str(bundle))
    monkeypatch.delenv("LLA_LLAMA_SERVER", raising=False)
    st = {t.id: t for t in tools.status()}
    assert st["java"].found and st["java"].bundled and "21.0.5" in (st["java"].version or "")
    assert st["llama-server"].found and st["llama-server"].bundled and "4500" in (st["llama-server"].version or "")
    assert st["java"].installHint is None


def test_route(tmp_path: Path) -> None:
    c, _ = make_test_client(tmp_path)
    with c:
        r = c.get("/api/v1/tools")
        assert r.status_code == 200
        assert {t["id"] for t in r.json()["tools"]} == {"ffmpeg", "llama-server", "java"}
