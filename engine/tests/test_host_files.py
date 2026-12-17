"""Video hosts whose download page hands out the original file (app/media/hosts.py): FlixCloud."""

from __future__ import annotations

import functools
import http.server
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.api.common import make_test_client
from app.media import hosts

TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJ2aWRlb19pZCI6IjkyZmYifQ.QpqEEzmvDjo1wiwGL9KJba7AbfFW6dinMWreQNGxvTw"
FID = "92ffef78-4f74-4529-b375-8f08e034b970"


def data_doc(disabled: bool = False, base: str = "https://fetch8.flixcloud.cc") -> dict[str, Any]:
    """`/d/<code>/__data.json` as FlixCloud served it on 2026-12-16 (SvelteKit's flattened data), shortened."""
    return {"type": "data", "nodes": [None, {"type": "data", "data": [
        {"video": 1, "download": 15},
        {"fileId": 2, "accessId": 3, "filename": 4, "sizeBytes": 5, "sizeHuman": 6, "durationHuman": 7,
         "resolution": 8, "codec": 9, "format": 10, "hasSubtitles": 11, "createdAt": 12, "thumbnailUrl": 13,
         "playerUrl": 14},
        FID, "ezhl8fmbsmqk", "MASHLE.S01E02.1080p.BluRay.REMUX.AVC.FLAC.2.0-NAN0.mkv", 626239000, "597 MB", "23:42",
        "1080p", "H264", "HLS", True, "2026-06-03", f"https://fetch8.flixcloud.cc/thumbnail/{FID}",
        "/e/ezhl8fmbsmqk?v=2&autoplay=true",
        {"disabled": 16, "base": 17, "token": 18}, disabled, base, TOKEN]}]}


def test_known_hosts() -> None:
    assert hosts.host_page("https://flixcloud.cc/e/ezhl8fmbsmqk") == "https://flixcloud.cc/d/ezhl8fmbsmqk"
    assert hosts.host_page("https://flixcloud.cc/e/ezhl8fmbsmqk?v=2&autoplay=true") == "https://flixcloud.cc/d/ezhl8fmbsmqk"
    assert hosts.host_page("https://flixcloud.cc/d/ezhl8fmbsmqk/") == "https://flixcloud.cc/d/ezhl8fmbsmqk"
    for other in ("http://flixcloud.cc/e/ezhl8fmbsmqk", "https://flixcloud.cc.evil.test/e/ezhl8fmbsmqk",
                  "https://fetch8.flixcloud.cc/_v8/x/master.m3u8", "https://other.test/e/ezhl8fmbsmqk", ""):
        assert hosts.host_page(other) is None, other


def test_reads_the_download_link_from_the_page_data() -> None:
    root = hosts.page_data(data_doc())
    assert root is not None
    assert hosts.file_link(root) == (f"https://fetch8.flixcloud.cc/download/{FID}?token={TOKEN}",
                                     "MASHLE.S01E02.1080p.BluRay.REMUX.AVC.FLAC.2.0-NAN0.mkv", 626239000)
    with pytest.raises(hosts.HostFileError, match="switched off"):
        hosts.file_link(hosts.page_data(data_doc(disabled=True)) or {})
    with pytest.raises(hosts.HostFileError, match="didn't list"):  # the link goes nowhere but the host's own servers
        hosts.file_link(hosts.page_data(data_doc(base="https://evil.test")) or {})
    assert hosts.page_data({"type": "data", "nodes": [None, {"type": "data", "data": [{"x": 1}, 2]}]}) is None


def test_resolve_follows_the_token_link_to_the_file() -> None:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(f"{req.url.host}{req.url.path} ref={req.headers.get('referer')} ua={req.headers.get('user-agent')}")
        if req.url.path == "/d/ezhl8fmbsmqk/__data.json":
            return httpx.Response(200, json=data_doc())
        if req.url.path == f"/download/{FID}" and req.url.params.get("token") == TOKEN:
            return httpx.Response(302, headers={"location": f"https://dl.spacedl.test/dl/{FID}/33d9.mkv?exp=1&sig=2"})
        return httpx.Response(404)

    f = hosts.resolve("https://flixcloud.cc/e/ezhl8fmbsmqk", "UA/1", transport=httpx.MockTransport(handler))
    assert f.url == f"https://dl.spacedl.test/dl/{FID}/33d9.mkv?exp=1&sig=2" and f.size == 626239000
    assert seen == ["flixcloud.cc/d/ezhl8fmbsmqk/__data.json ref=https://flixcloud.cc/d/ezhl8fmbsmqk ua=UA/1",
                    f"fetch8.flixcloud.cc/download/{FID} ref=https://flixcloud.cc/d/ezhl8fmbsmqk ua=UA/1"]
    gone = httpx.MockTransport(lambda r: httpx.Response(404))
    with pytest.raises(hosts.HostFileError, match="no longer has"):
        hosts.resolve("https://flixcloud.cc/e/ezhl8fmbsmqk", transport=gone)
    refused = httpx.MockTransport(lambda r: httpx.Response(200, json=data_doc()) if "__data" in r.url.path
                                  else httpx.Response(403))
    with pytest.raises(hosts.HostFileError, match="HTTP 403"):
        hosts.resolve("https://flixcloud.cc/e/ezhl8fmbsmqk", transport=refused)


def test_from_flixcloud_saves_the_hosts_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """POST /downloads with the host's player URL: the original file is fetched (no page, no stream), named after
    the page's title, in the library."""
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    files = tmp_path / "files"
    files.mkdir()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=3:s=160x120:r=10",
                    "-f", "lavfi", "-i", "sine=f=440:d=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "flac",
                    "-shortest", str(files / "33d974f6a0cc7c77.mkv")], check=True)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(
        type("Q", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(files)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    asked: list[tuple[str, str | None]] = []

    def fake_resolve(url: str, ua: str | None = None, transport: Any = None) -> hosts.HostFile:
        asked.append((url, ua))
        return hosts.HostFile(f"http://127.0.0.1:{srv.server_address[1]}/33d974f6a0cc7c77.mkv?exp=1&sig=2",
                              "MASHLE.S01E02.mkv", None)

    monkeypatch.setattr(hosts, "resolve", fake_resolve)
    client, _app = make_test_client(tmp_path / "data")
    try:
        with client:
            r = client.post("/api/v1/downloads", json={
                "strategy": "captured", "pageUrl": "https://reanime.test/watch/mashle?ep=2",
                "streamUrl": "https://flixcloud.cc/d/ezhl8fmbsmqk", "headers": {"User-Agent": "UA/1"},
                "title": "MASHLE: MAGIC AND MUSCLES - Episode 2 | Re:ANIME"})
            assert r.status_code == 200, r.text
            job_id = r.json()["jobId"]
            for _ in range(150):
                job = next(j for j in client.get("/api/v1/jobs").json()["jobs"] if str(j["id"]) == job_id)
                if job["status"] in ("done", "failed"):
                    break
                time.sleep(0.2)
            assert job["status"] == "done", job
            assert asked == [("https://flixcloud.cc/d/ezhl8fmbsmqk", "UA/1")]
            assert sorted(p.name for p in (tmp_path / "lib").iterdir() if p.is_file()) == [
                "MASHLE - MAGIC AND MUSCLES - Episode 2.mkv"]
    finally:
        srv.shutdown()


def test_a_host_that_refuses_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.media import downloads as D

    def refuse(url: str, ua: str | None = None, transport: Any = None) -> hosts.HostFile:
        raise hosts.HostFileError("The host has switched off downloads for this video.")

    monkeypatch.setattr(hosts, "resolve", refuse)
    monkeypatch.setattr(D, "run_ytdlp", lambda *a: pytest.fail("no other way is tried"))
    eng = type("E", (), {"net": type("N", (), {"guard": staticmethod(lambda _w: None)})()})()
    with pytest.raises(D.DownloadFailed, match="switched off"):
        D.download_job(eng, {"strategy": "captured", "url": "https://flixcloud.cc/e/ezhl8fmbsmqk",
                             "pageUrl": "https://reanime.test/watch/x", "mediaId": "m"}, lambda *_: None)
