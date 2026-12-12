import hashlib
import threading
from pathlib import Path

import httpx
import pytest

from app.ai import downloader
from app.ai.registry import parse_entry

DATA = bytes(range(256)) * 4096  # 1 MiB
SHA = hashlib.sha256(DATA).hexdigest()


def _handler(calls: list[str | None], fail_after: int | None = None):  # type: ignore[no-untyped-def]
    def handle(req: httpx.Request) -> httpx.Response:
        rng = req.headers.get("range")
        calls.append(rng)
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        if start >= len(DATA):
            return httpx.Response(416)
        body = DATA[start:]
        return httpx.Response(206 if rng else 200, content=body,
                              headers={"content-length": str(len(body))})
    return handle


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("LLA_OFFLINE", raising=False)


def _client(calls):  # type: ignore[no-untyped-def]
    return httpx.Client(transport=httpx.MockTransport(_handler(calls)))


def test_download_verifies_and_reports_progress(tmp_path: Path) -> None:
    calls: list[str | None] = []
    seen: list[int] = []
    dest = tmp_path / "a" / "f.bin"
    downloader.download_file("https://x/f", dest, sha256=SHA, client=_client(calls),
                             progress=lambda d, t: seen.append(d))
    assert dest.read_bytes() == DATA and not dest.with_name("f.bin.part").exists()
    assert seen[-1] == len(DATA)


def test_resume_uses_range(tmp_path: Path) -> None:
    dest = tmp_path / "f.bin"
    dest.with_name("f.bin.part").write_bytes(DATA[:1000])
    calls: list[str | None] = []
    downloader.download_file("https://x/f", dest, sha256=SHA, client=_client(calls))
    assert calls == ["bytes=1000-"] and dest.read_bytes() == DATA


def test_complete_part_416(tmp_path: Path) -> None:
    dest = tmp_path / "f.bin"
    dest.with_name("f.bin.part").write_bytes(DATA)
    downloader.download_file("https://x/f", dest, sha256=SHA, client=_client([]))
    assert dest.read_bytes() == DATA


def test_sha_mismatch_removes_part(tmp_path: Path) -> None:
    dest = tmp_path / "f.bin"
    with pytest.raises(downloader.DownloadError, match="sha256"):
        downloader.download_file("https://x/f", dest, sha256="0" * 64, client=_client([]))
    assert not dest.exists() and not dest.with_name("f.bin.part").exists()


def test_tofu(tmp_path: Path) -> None:
    dest = tmp_path / "f.bin"
    downloader.download_file("https://x/t", dest, client=_client([]))
    assert downloader._tofu_get("https://x/t") == SHA
    dest.unlink()
    other = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"zz")))
    with pytest.raises(downloader.DownloadError, match="TOFU"):
        downloader.download_file("https://x/t", dest, client=other)


def test_cancel(tmp_path: Path) -> None:
    ev = threading.Event()
    ev.set()
    with pytest.raises(downloader.Cancelled):
        downloader.download_file("https://x/f", tmp_path / "f", client=_client([]), cancel=ev)


def test_offline_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.net import NetworkUnavailable

    monkeypatch.setenv("LLA_OFFLINE", "1")
    with pytest.raises(NetworkUnavailable):
        downloader.download_file("https://x/f", tmp_path / "f", client=_client([]))


def test_download_item_multi_file_and_installed(tmp_path: Path) -> None:
    item = parse_entry({
        "id": "t-asset", "files": [
            {"url": "https://x/one.bin", "sha256": SHA, "size_gb": 0.001},
            {"url": "https://x/two.bin", "size_gb": 0.001}]})
    assert item.entry.kind == "asset" and not item.is_installed()
    prog: list[tuple[int, int | None]] = []
    downloader.download_item(item, client=_client([]), progress=lambda d, t: prog.append((d, t)))
    assert item.is_installed()
    assert prog[-1][0] == prog[-1][1]


def test_parse_fragment_snake_case_and_bad_names() -> None:
    item = parse_entry({"id": "f", "kind": "asset", "file": {"url": "https://x/a/b.zip",
                        "size_gb": 0.5}, "requires": {"weights_gb": 0.5}, "extract": "zip"})
    assert item.files[0].name == "b.zip" and item.entry.requires.weightsGb == 0.5
    with pytest.raises(ValueError):
        parse_entry({"id": "g", "files": [{"url": "https://x/y", "name": "../evil"}]})
