"""The downloader works the same on every site: no per-site rules.

Offline: a local web server plays the part of "some website" (a page with an embedded <video>, a direct file, an
HLS stream with a URL that doesn't end in .m3u8), and the real yt-dlp + download job path runs against it.
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.api.common import make_test_client
from app.contracts import MediaRef
from app.media import downloads as D

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


# ---------------------------------------------------------------- pure helpers

def test_pick_video_takes_the_main_video_from_a_page() -> None:
    page = {"_type": "playlist", "entries": [
        {"id": "ad", "duration": 15}, {"id": "episode", "duration": 1400}, {"id": "teaser", "duration": 60}]}
    assert D.pick_video(page)["id"] == "episode"
    assert D.pick_video({"_type": "playlist", "entries": [{"id": "a"}, {"id": "b"}]})["id"] == "a"
    nested = {"_type": "multi_video", "entries": [{"_type": "playlist", "entries": [{"id": "x", "duration": 3}]}]}
    assert D.pick_video(nested)["id"] == "x"
    with pytest.raises(D.DownloadFailed, match="No video"):
        D.pick_video({"_type": "playlist", "entries": []})
    for live in ({"is_live": True}, {"live_status": "is_upcoming"}):
        with pytest.raises(D.DownloadFailed, match="live stream"):
            D.pick_video(live)
    assert D.pick_video({"id": "vod", "live_status": "was_live"})["id"] == "vod"


@pytest.mark.parametrize(("msg", "expect"), [
    ("ERROR: [x] 1: Account authentication is required. Use --cookies-from-browser", "signed in"),
    ("ERROR: [x] 1: The web client only works when logged-in", "signed in"),
    ("This video is only available for members", "signed in"),
    ("ERROR: [x] 1: This video may be deleted or geo-restricted", "region"),
    ("ERROR: [x] 1: Private video. Sign in if you've been granted access", "signed in"),
    ("ERROR: [x] 1: Video unavailable", "no longer available"),
    ("ERROR: Unsupported URL: https://example.org/page", "No video found"),
    ("ERROR: This format is DRM protected", "DRM"),
    ("HTTP Error 403: Forbidden", "refused"),
    ("something else entirely", None),
])
def test_friendly_errors(msg: str, expect: str | None) -> None:
    got = D.friendly_error(msg)
    assert (got is None) if expect is None else (got is not None and expect in got)


def test_options_are_the_same_for_every_site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_NODE", "/opt/app/LanguageCaptions")

    class S:
        targetLangs = ["ja"]  # noqa: RUF012
        helpLang = "en"
        user = {"downloads": {"cookiesFrom": "brave"}}  # noqa: RUF012

    eng = type("E", (), {"settings": type("St", (), {"get": staticmethod(lambda: S())})(),
                         "media": type("M", (), {"get": staticmethod(lambda _m: {})})()})()
    o = D.ytdlp_options(eng, {"mediaId": "m", "headers": {"Range": "bytes=0-", "Referer": "https://site/"}}, tmp_path)
    assert o["js_runtimes"]["node"] == {"path": "/opt/app/LanguageCaptions"}
    assert o["cookiesfrombrowser"] == ("brave",)
    assert o["http_headers"] == {"Referer": "https://site/"}  # Range/Host/Content-Length never forwarded
    assert o["format_sort"][0] == "res:1080" and "hevc" in o["format"]
    S.user = {}
    assert "cookiesfrombrowser" not in D.ytdlp_options(eng, {"mediaId": "m"}, tmp_path)


def test_captured_tries_the_page_first_then_the_stream(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def fake_ytdlp(engine: Any, payload: dict[str, Any], progress: Any) -> Path:
        calls.append(payload)
        if payload["url"] == "https://site/watch/1":
            raise D.DownloadFailed("No video found on this page.")
        f = tmp_path / "v.mp4"
        f.write_bytes(b"x" * 2048)
        return f

    monkeypatch.setattr(D, "run_ytdlp", fake_ytdlp)
    monkeypatch.setattr("app.media.library.process_media", lambda *a, **k: {})
    eng = type("E", (), {"db": type("DB", (), {"execute": staticmethod(lambda *a: None)})(),
                         "media": type("M", (), {"get": staticmethod(lambda _m: None)})()})()
    D.download_job(eng, {"strategy": "captured", "url": "https://cdn/x/master.m3u8", "pageUrl": "https://site/watch/1",
                         "headers": {"Cookie": "cdn=1", "User-Agent": "UA"}, "mediaId": "m"}, lambda *_: None)
    assert [c["url"] for c in calls] == ["https://site/watch/1", "https://cdn/x/master.m3u8"]
    assert calls[0]["headers"] == {"User-Agent": "UA"}  # the stream host's cookie is not sent to the page
    assert calls[1]["headers"]["Cookie"] == "cdn=1"


# ---------------------------------------------------------------- real yt-dlp against a local "website"

BUSY: dict[str, dict[str, int]] = {}

@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    root = tmp_path_factory.mktemp("site")
    ff = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=4:s=160x120:r=10",
          "-f", "lavfi", "-i", "sine=f=440:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"]
    subprocess.run([*ff, str(root / "clip.mp4")], check=True)
    (root / "hls").mkdir()
    subprocess.run([*ff, "-f", "hls", "-hls_time", "1", "-hls_list_size", "0",
                    "-hls_segment_filename", str(root / "hls" / "s%02d.ts"), str(root / "hls" / "index.m3u8")],
                   check=True)
    (root / "pieces").mkdir()  # keyframe every second: 4 pieces of 1 s
    subprocess.run([*ff, "-g", "10", "-f", "hls", "-hls_time", "1", "-hls_list_size", "0",
                    "-hls_segment_filename", str(root / "pieces" / "p%02d.ts"), str(root / "pieces" / "index.m3u8")],
                   check=True)
    (root / "watch.html").write_text(
        "<!doctype html><html><head><title>Episode 1 – A Site</title></head><body>"
        '<video controls src="/clip.mp4"></video></body></html>', encoding="utf-8")

    busy = {"now": 0, "refused": 0}
    lock = threading.Lock()

    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def guess_type(self, path: Any) -> str:
            return "application/vnd.apple.mpegurl" if str(path).endswith("m3u8") else super().guess_type(path)

        def do_GET(self) -> None:
            if self.path.startswith(("/refused/", "/page/")):  # a host that answers with a web page, not video
                body = b"<!DOCTYPE html><html><body>Checking your browser...</body></html>"
                self.send_response(403 if self.path.startswith("/refused/") else 200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/disguised"):  # segments named like images (tsukuyomi.tv's proxy, 2026-12-16)
                text = (root / "hls" / "index.m3u8").read_text(encoding="utf-8")
                body = re.sub(r"\n(s\d+)\.ts", r"\n/img/\1.jpg", text).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/busy/"):  # a host that refuses (429) more than 2 requests at once
                if self.path.endswith(".m3u8"):
                    self.path = "/pieces/index.m3u8"
                    super().do_GET()
                    return
                with lock:
                    over = busy["now"] >= 2
                    busy["refused" if over else "now"] += 1
                if over:
                    self.send_error(429, "Too Many Requests")
                    return
                try:
                    time.sleep(0.4)
                    self.path = "/pieces/" + self.path.rsplit("/", 1)[1]
                    super().do_GET()
                finally:
                    with lock:
                        busy["now"] -= 1
                return
            if self.path.startswith("/img/"):
                data = (root / "hls" / (self.path[5:].removesuffix(".jpg") + ".ts")).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/manifest"):  # a stream URL that doesn't say what it is
                body = (root / "hls" / "index.m3u8").read_text(encoding="utf-8").replace("\ns", "\n/hls/s").encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    BUSY.update(busy=busy)
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.mark.parametrize("path", ["/watch.html", "/clip.mp4", "/hls/index.m3u8"])
def test_real_download_from_a_generic_site(site: str, path: str, tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    client, app = make_test_client(tmp_path / "data")
    with client:
        engine = app.state.engine
        media_id = D.url_media_id(site + path)
        engine.media.upsert(MediaRef(mediaId=media_id, source="local", url=site + path, title=site + path), None)
        out = D.download_job(engine, {"strategy": "url", "url": site + path, "mediaId": media_id},
                             lambda *_: None)
        f = Path(out["path"])
        assert f.is_file() and f.stat().st_size > 1000 and f.parent == tmp_path / "lib"  # the library's top folder
        row = engine.db.query_one("SELECT title, local_path, duration_ms FROM media WHERE id=?", (media_id,))
        assert row["local_path"] == str(f) and 3000 <= (row["duration_ms"] or 0) <= 5000
        if path == "/watch.html":
            assert "Episode 1" in row["title"] and f.name.startswith("Episode 1")


def test_captured_stream_with_an_opaque_url(site: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    client, app = make_test_client(tmp_path / "data")
    with client:
        engine = app.state.engine
        out = D.download_job(engine, {"strategy": "captured", "url": site + "/manifest?id=42",
                                      "pageUrl": site + "/nothing-here", "headers": {"Referer": site + "/"},
                                      "mediaId": "url-captured"}, lambda *_: None)
        assert Path(out["path"]).is_file()


def test_captured_stream_whose_segments_are_named_like_images(site: str, tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    if not D.hls_unpicky_supported():
        pytest.skip("this ffmpeg doesn't check segment names")
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    # yt-dlp fails on it too: go straight to the ffmpeg fallback that failed with "Error opening output files"
    monkeypatch.setattr(D, "run_ytdlp", lambda *a, **k: (_ for _ in ()).throw(D.DownloadFailed("yt-dlp: no")))
    client, app = make_test_client(tmp_path / "data")
    with client:
        out = D.download_job(app.state.engine, {"strategy": "captured", "url": site + "/disguised?t=1",
                                                "pageUrl": site + "/nothing-here", "headers": {"Referer": site + "/"},
                                                "mediaId": "url-disguised"}, lambda *_: None)
        f = Path(out["path"])
        assert f.is_file() and f.stat().st_size > 1000


def test_page_without_video_says_so(site: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    client, app = make_test_client(tmp_path / "data")
    (Path(os.environ["LLA_LIBRARY_DIR"])).mkdir(parents=True, exist_ok=True)
    with client, pytest.raises(D.DownloadFailed):
        D.download_job(app.state.engine, {"strategy": "url", "url": site + "/missing.html", "mediaId": "u"},
                       lambda *_: None)


# ---------------------------------------------------------------- segment-by-segment (extension, strategy 3)

def test_merge_webvtt_segments() -> None:
    from app.media.ingest import merge_webvtt

    seg = ("WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:{ts},LOCAL:00:00:00.000\n\n"
           "00:00:{a}.000 --> 00:00:{b}.000\n{text}\n").format
    out = merge_webvtt([seg(ts=900000, a="01", b="02", text="一").encode(),
                        # same cue repeated across a boundary, then a segment whose map moved by 10 s
                        seg(ts=900000, a="01", b="02", text="一").encode(),
                        seg(ts=1800000, a="00", b="01", text="二").encode()])
    assert out.count("-->") == 2
    assert "00:00:01.000 --> 00:00:02.000\n一" in out and "00:00:10.000 --> 00:00:11.000\n二" in out


def test_ingest_with_separate_audio_and_subtitles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A site whose HLS has video-only variants, a separate audio playlist and WebVTT subtitle playlists, fetched
    segment by segment in the page: the saved file has sound and the subtitles become tracks."""
    import base64
    import time

    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    src = tmp_path / "src"
    src.mkdir()
    for kind, args in (("v", ["-f", "lavfi", "-i", "testsrc=d=4:s=160x120:r=10", "-c:v", "libx264", "-pix_fmt",
                              "yuv420p", "-g", "10"]),
                       ("a", ["-f", "lavfi", "-i", "sine=f=440:d=4", "-c:a", "aac"])):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args, "-f", "segment", "-segment_time", "1",
                        "-segment_format", "mpegts", str(src / f"{kind}%02d.ts")], check=True)
    video, audio = sorted(src.glob("v*.ts")), sorted(src.glob("a*.ts"))
    vtt = [f"WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:126000,LOCAL:00:00:00.000\n\n00:00:0{i}.000 --> 00:00:0{i}.800\n台詞{i}\n"
           for i in range(3)]
    client, app = make_test_client(tmp_path / "data")
    with client:
        tracks = [{"id": "a", "segments": len(audio), "hasInit": False},
                  {"id": "s0", "segments": 3, "lang": "jpn", "name": "日本語"},
                  {"id": "s1", "segments": 3, "lang": "en"}]  # s1 stays incomplete (the site refused a segment)
        iid = client.post("/api/v1/downloads/ingest", json={"segments": len(video), "pageUrl": "https://x.test/ep2",
                                                            "title": "Ep 2", "tracks": tracks}).json()["ingestId"]

        def put(track: str, i: int, data: bytes) -> None:
            r = client.post(f"/api/v1/downloads/ingest/{iid}/segments/{i}?track={track}",
                            json={"dataB64": base64.b64encode(data).decode()})
            assert r.status_code == 200, r.text

        for i, p in enumerate(video):
            put("v", i, p.read_bytes())
        for i, p in enumerate(audio[:-1]):
            put("a", i, p.read_bytes())
        assert client.post(f"/api/v1/downloads/ingest/{iid}/end", json={}).status_code == 422  # audio incomplete
        put("a", len(audio) - 1, audio[-1].read_bytes())
        for i, t in enumerate(vtt):
            put("s0", i, t.encode())
        put("s1", 0, vtt[0].encode())
        assert client.post(f"/api/v1/downloads/ingest/{iid}/segments/0?track=zz",
                           json={"dataB64": ""}).status_code == 422
        res = client.post(f"/api/v1/downloads/ingest/{iid}/end", json={}).json()
        for _ in range(150):
            job = next(j for j in client.get("/api/v1/jobs").json()["jobs"] if str(j["id"]) == res["jobId"])
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.2)
        assert job["status"] == "done", job
        row = app.state.engine.db.query_one("SELECT local_path FROM media WHERE id=?", (res["mediaId"],))
        f = Path(row["local_path"])
        streams = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
                                  str(f)], capture_output=True, text=True, check=True).stdout.split()
        assert sorted(streams) == ["audio", "video"]
        assert [p.name for p in f.parent.glob(f"{f.stem}.*.vtt")] == [f"{f.stem}.ja.vtt"]
        tracks_out = client.get(f"/api/v1/media/{res['mediaId']}").json()["tracks"]
        assert [t["lang"] for t in tracks_out] == ["ja"]


def test_ingest_resumes_after_the_tab_was_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Closing the tab half way keeps what arrived; starting again on the same page continues the same download."""
    import base64
    import os
    import time as _t

    from app.media import ingest

    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    src = tmp_path / "src"
    src.mkdir()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=4:s=160x120:r=10", "-f",
                    "lavfi", "-i", "sine=f=440:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "10", "-c:a",
                    "aac", "-shortest", "-f", "segment", "-segment_time", "1", "-segment_format", "mpegts",
                    str(src / "%02d.ts")], check=True)
    segs = sorted(src.glob("*.ts"))
    client, app = make_test_client(tmp_path / "data")
    with client:
        def begin(page: str, n: int = len(segs)) -> dict[str, Any]:
            r = client.post("/api/v1/downloads/ingest", json={"segments": n, "pageUrl": page, "title": "Ep 3"})
            assert r.status_code == 200, r.text
            return r.json()

        def put(iid: str, i: int) -> None:
            assert client.post(f"/api/v1/downloads/ingest/{iid}/segments/{i}",
                               json={"dataB64": base64.b64encode(segs[i].read_bytes()).decode()}).status_code == 200

        first = begin("https://x.test/ep3")
        assert first["resumed"] is False and first["received"] == {}
        put(first["ingestId"], 0)
        put(first["ingestId"], 1)
        # … the tab is closed here: nothing else arrives, nothing is thrown away
        assert client.get("/api/v1/downloads/ingest").json()["ingests"] == [
            {"ingestId": first["ingestId"], "pageUrl": "https://x.test/ep3", "title": "Ep 3",
             "mediaId": ingest.unfinished(app.state.engine)[0]["mediaId"], "done": 2, "total": len(segs), "capture": False,
             "player": False}]
        assert begin("https://x.test/ep4")["ingestId"] != first["ingestId"]  # another page: a new download
        assert begin("https://x.test/ep3", len(segs) + 1)["ingestId"] != first["ingestId"]  # another stream

        again = begin("https://x.test/ep3#t=40")  # the page reopened
        assert again == {"ingestId": first["ingestId"], "resumed": True, "received": {"v": [0, 1]}, "tracks": {}, "covered": []}
        for i in range(2, len(segs)):
            put(again["ingestId"], i)
        res = client.post(f"/api/v1/downloads/ingest/{again['ingestId']}/end", json={}).json()
        assert all(u["ingestId"] != again["ingestId"] for u in ingest.unfinished(app.state.engine))
        for _ in range(150):
            job = next(j for j in client.get("/api/v1/jobs").json()["jobs"] if str(j["id"]) == res["jobId"])
            if job["status"] in ("done", "failed"):
                break
            _t.sleep(0.2)
        assert job["status"] == "done", job

        # partial downloads nobody came back to are dropped after KEEP_UNFINISHED_DAYS
        stale = ingest.unfinished(app.state.engine)
        assert stale
        old = _t.time() - (ingest.KEEP_UNFINISHED_DAYS + 1) * 86400
        for u in stale:
            for p in (ingest._root(app.state.engine) / u["ingestId"]).rglob("*"):
                os.utime(p, (old, old))
        begin("https://x.test/ep9")
        assert {u["pageUrl"] for u in ingest.unfinished(app.state.engine)} == {"https://x.test/ep9"}


def test_resume_when_the_subtitle_tracks_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Second visit lists other subtitle tracks (reordered, one new, one gone, one in a language the user neither
    studies nor reads): the download still resumes, the subtitles that arrived are kept, the unwanted language is
    never fetched, and every complete track ends up saved."""
    import base64

    from app.media import ingest

    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setattr(D, "_wanted_langs", lambda engine, *extra: ["ko", "ja", "en"])
    client, app = make_test_client(tmp_path / "data")
    vtt = "WEBVTT\n\n00:00:0{i}.000 --> 00:00:0{i}.500\n{lang} {i}\n"
    with client:
        def begin(subs: list[tuple[str, str]]) -> dict[str, Any]:
            tracks = [{"id": "a", "segments": 2}] + [{"id": f"s{i}", "segments": 2, "lang": lang, "name": name}
                                                     for i, (lang, name) in enumerate(subs)]
            r = client.post("/api/v1/downloads/ingest", json={"segments": 2, "pageUrl": "https://x.test/ep5",
                                                              "tracks": tracks})
            assert r.status_code == 200, r.text
            return r.json()

        def put(iid: str, track: str, i: int, data: bytes = b"\x47" * 400) -> None:
            r = client.post(f"/api/v1/downloads/ingest/{iid}/segments/{i}?track={track}",
                            json={"dataB64": base64.b64encode(data).decode()})
            assert r.status_code == 200, r.text

        one = begin([("ja", "日本語"), ("en", "English")])
        iid = one["ingestId"]
        assert one["tracks"] == {"a": "a", "s0": "s0", "s1": "s1"}
        put(iid, "v", 0)
        put(iid, "s0", 0, vtt.format(i=0, lang="ja").encode())
        put(iid, "s0", 1, vtt.format(i=1, lang="ja").encode())
        put(iid, "s1", 0, vtt.format(i=0, lang="en").encode())

        # the tab is closed; next visit the site lists Spanish, Korean, then Japanese, and no English
        two = begin([("es", "Español"), ("ko", "한국어"), ("ja", "日本語")])
        assert two["ingestId"] == iid and two["resumed"]
        # Japanese keeps its id, Korean is new, Spanish (not studied, not read) gets none: the extension skips it
        assert two["tracks"] == {"a": "a", "s1": "s2", "s2": "s0"}
        assert two["received"] == {"v": [0], "s0": [0, 1], "s1": [0]}

        # a different audio track is a different stream: a new download
        other = client.post("/api/v1/downloads/ingest", json={"segments": 2, "pageUrl": "https://x.test/ep5",
                                                              "tracks": [{"id": "a", "segments": 3}]}).json()
        assert other["ingestId"] != iid
        client.post(f"/api/v1/downloads/ingest/{other['ingestId']}/end", json={"ok": False})

        meta_tracks = json.loads((ingest._root(app.state.engine) / iid / "meta.json").read_text())["tracks"]
        assert {k: v["lang"] for k, v in meta_tracks.items()} == {"a": None, "s0": "ja", "s1": "en", "s2": "ko"}
        put(iid, "s2", 0, vtt.format(i=0, lang="ko").encode())
        put(iid, "s2", 1, vtt.format(i=1, lang="ko").encode())
        out = tmp_path / "x.mp4"
        written = ingest._subtitles(json.loads((ingest._root(app.state.engine) / iid / "meta.json").read_text()),
                                    ingest._root(app.state.engine) / iid, out)
        assert sorted(p.name for p in written) == ["x.ja.vtt", "x.ko.vtt"]  # English never completed: left out
        assert "ja 1" in (tmp_path / "x.ja.vtt").read_text()


@pytest.mark.parametrize("path", ["/refused/master.m3u8", "/page/master.m3u8"])
def test_a_stream_host_that_sends_a_web_page_gets_a_plain_answer(site: str, path: str, tmp_path: Path,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    client, app = make_test_client(tmp_path / "data")
    with client:
        engine = app.state.engine
        with pytest.raises(D.DownloadFailed, match="In-browser"):
            D.download_job(engine, {"strategy": "captured", "url": site + path, "pageUrl": site + "/page/watch",
                                    "headers": {"User-Agent": "UA"}, "mediaId": "m-blocked"}, lambda *_: None)


def test_progress_says_speed_and_time_left() -> None:
    assert D.progress_message({"speed": 234_000, "eta": 2700}) == "Downloading · 234 KB/s · about 45 min left"
    assert D.progress_message({"speed": 3_400_000, "eta": 30}) == "Downloading · 3.4 MB/s · less than a minute left"
    assert D.progress_message({"speed": 50_000, "eta": 4500}) == "Downloading · 50 KB/s · about 1 h 15 min left"
    assert D.progress_message({}) == "Downloading"


def test_a_host_that_refuses_busy_downloads_gets_every_piece(site: str, tmp_path: Path,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """The host answers 429 when more than 2 pieces are asked for at once: the download waits and asks again (and
    would resume with fewer connections), and ends with every piece, no gap."""
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    monkeypatch.setattr(D, "backoff", lambda n: 0.2)
    client, app = make_test_client(tmp_path / "data")
    with client:
        url = site + "/busy/index.m3u8"
        engine = app.state.engine
        engine.media.upsert(MediaRef(mediaId="url-busy", source="local", url=url, title="busy"), None)
        out = D.download_job(engine, {"strategy": "url", "url": url, "mediaId": "url-busy"}, lambda *_: None)
        row = engine.db.query_one("SELECT duration_ms FROM media WHERE id=?", ("url-busy",))
        assert Path(out["path"]).is_file() and 3500 <= (row["duration_ms"] or 0) <= 5000
        assert BUSY["busy"]["refused"] > 0  # the host really did refuse some requests


def test_fewer_connections_each_time_the_host_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    tried: list[int] = []
    said: list[str] = []

    def fetch(_e: Any, _u: str, opts: dict[str, Any], _m: str) -> dict[str, Any]:
        tried.append(opts["concurrent_fragment_downloads"])
        if len(tried) < 3:
            raise RuntimeError("ERROR: fragment 7 not found, unable to continue (HTTP Error 429: Too Many Requests)")
        return {"ok": True}

    monkeypatch.setattr(D, "_ytdlp_fetch", fetch)
    monkeypatch.setattr(D.time, "sleep", lambda _s: None)
    eng = type("E", (), {"net": type("N", (), {"offline": False})()})()
    assert D._fetch_slowing_down(eng, "u", {}, "m", said.append) == {"ok": True}
    assert tried == [8, 4, 2]
    assert said[-1] == "The site is refusing requests: slowing down to 2 connections"

    tried.clear()
    def unsupported(*_a: Any) -> dict[str, Any]:
        tried.append(1)
        raise RuntimeError("Unsupported URL")

    monkeypatch.setattr(D, "_ytdlp_fetch", unsupported)
    with pytest.raises(RuntimeError, match="Unsupported"):
        D._fetch_slowing_down(eng, "u", {}, "m", said.append)
    assert tried == [1]  # other failures aren't retried


def test_which_failures_mean_slow_down() -> None:
    for m in ("HTTP Error 429: Too Many Requests", "fragment 12 not found, unable to continue", "HTTP Error 503",
              "The read operation timed out", "Connection reset by peer"):
        assert D.host_refusing(m), m
    for m in ("HTTP Error 404: Not Found", "Unsupported URL", "Downloaded 1500 bytes", "This video is DRM protected"):
        assert not D.host_refusing(m), m
    assert [D.backoff(n) for n in (0, 1, 2, 3, 9)] == [1, 2, 4, 8, 60]


def test_ffmpeg_capture_is_tied_to_the_engine_and_never_shows_a_half_file(site: str, tmp_path: Path,
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-12-16: an ffmpeg left running by a stopped engine wrote the video under its final name; the restarted
    engine took the half-written file for a finished download."""
    import app.ai.llama_server as LS

    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    seen: list[list[str]] = []
    real = LS.spawn_tied

    def spawn(args: list[str], **kw: Any) -> Any:
        out = Path(args[-1])
        seen.append(args)
        assert out.name.endswith(".capture.mp4")  # written under a work name …
        return real(args, **kw)

    monkeypatch.setattr(LS, "spawn_tied", spawn)
    eng = type("E", (), {"net": type("N", (), {"guard": staticmethod(lambda *a: None)})()})()
    out = D.run_ffmpeg_capture(eng, {"url": site + "/hls/index.m3u8", "mediaId": "url-cap"}, lambda *_: None)
    assert seen and out.name == "url-cap.mp4" and out.stat().st_size > 1000  # … and renamed when complete
    assert not out.with_suffix(".capture.mp4").exists()
    with pytest.raises(D.DownloadFailed):
        D.run_ffmpeg_capture(eng, {"url": site + "/refused/x.m3u8", "mediaId": "url-bad"}, lambda *_: None)
    assert not list(out.parent.glob("url-bad*"))  # nothing left behind


def test_ingest_from_the_players_lists_with_subtitle_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Segments listed by the page's player (its playlists unreadable to us) plus the page's subtitle files: whole
    ASS/SRT files are kept as written, languages you neither study nor read are dropped, and a stopped save says
    it came from the player (it is continued through the player, never from the stream's URL)."""
    import base64
    import time

    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    src = tmp_path / "src"
    src.mkdir()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=3:s=160x120:r=10",
                    "-f", "lavfi", "-i", "sine=f=440:d=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "10",
                    "-c:a", "aac", "-f", "segment", "-segment_time", "1", "-segment_format", "mpegts",
                    str(src / "v%02d.ts")], check=True)
    video = sorted(src.glob("v*.ts"))
    ass = "[Script Info]\nTitle: x\n\n[Events]\nDialogue: 0,0:00:00.50,0:00:02.00,Default,,0,0,0,,Hello\n"
    srt = "1\n00:00:00,500 --> 00:00:02,000\nこんにちは\n"
    client, app = make_test_client(tmp_path / "data")
    with client:
        tracks = [{"id": "s0", "segments": 1, "lang": "en", "name": "English (ASS / Main)", "format": "ass"},
                  {"id": "s1", "segments": 1, "lang": "ja", "name": "Japanese (SRT)", "format": "srt"},
                  {"id": "s2", "segments": 1, "lang": "pl", "name": "Polish", "format": "srt"}]
        assert client.post("/api/v1/downloads/ingest", json={
            "segments": 1, "tracks": [{"id": "s0", "segments": 2, "format": "ass"}]}).status_code == 422
        begun = client.post("/api/v1/downloads/ingest", json={"segments": len(video), "pageUrl": "https://x.test/w/1",
                                                               "title": "Ep 1", "tracks": tracks, "player": True}).json()
        iid = begun["ingestId"]
        assert sorted(begun["tracks"]) == ["s0", "s1"]  # Polish: neither studied nor read

        def put(track: str, i: int, data: bytes) -> None:
            r = client.post(f"/api/v1/downloads/ingest/{iid}/segments/{i}?track={track}",
                            json={"dataB64": base64.b64encode(data).decode()})
            assert r.status_code == 200, r.text

        put("v", 0, video[0].read_bytes())
        left = client.get("/api/v1/downloads/ingest").json()["ingests"]
        assert [(u["ingestId"], u["player"]) for u in left] == [(iid, True)]
        for i, p in enumerate(video[1:], 1):
            put("v", i, p.read_bytes())
        put("s0", 0, ass.encode())
        put("s1", 0, srt.encode())
        res = client.post(f"/api/v1/downloads/ingest/{iid}/end", json={}).json()
        for _ in range(150):
            job = next(j for j in client.get("/api/v1/jobs").json()["jobs"] if str(j["id"]) == res["jobId"])
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.2)
        assert job["status"] == "done", job
        f = Path(app.state.engine.db.query_one("SELECT local_path FROM media WHERE id=?",
                                               (res["mediaId"],))["local_path"])
        assert sorted(p.name[len(f.stem):] for p in f.parent.glob(f"{f.stem}.*") if p != f) == [".en.ass", ".ja.srt"]
        assert (f.parent / f"{f.stem}.en.ass").read_text() == ass
