"""Saving what a page's player appended to its MediaSource (MSE capture): chunks arrive in append order, out of
time order after seeks, twice after a re-fetch, and at another quality after the player switched."""

from __future__ import annotations

import base64
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from app.api.common import make_test_client
from app.media import fmp4

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def _fmp4(path: Path, args: list[str]) -> tuple[bytes, list[bytes]]:
    """An fMP4 file split as a player appends it: the init segment, then one chunk per moof+mdat."""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args, "-movflags", "frag_keyframe+empty_moov+default_base_moof",
                    str(path)], check=True)
    b = path.read_bytes()
    init, frags, cur = b"", [], b""
    for kind, s, _c, e in fmp4.boxes(b):
        if kind in ("ftyp", "moov"):
            init += b[s:e]
        elif kind == "moof":
            cur = b[s:e]
        elif kind == "mdat":
            frags.append(cur + b[s:e])
    return init, frags


def _video(tmp: Path, name: str, size: str) -> tuple[bytes, list[bytes]]:
    return _fmp4(tmp / f"{name}.mp4", ["-f", "lavfi", "-i", f"testsrc=d=6:s={size}:r=10", "-c:v", "libx264",
                                       "-pix_fmt", "yuv420p", "-g", "10", "-an"])


def _audio(tmp: Path) -> tuple[bytes, list[bytes]]:
    return _fmp4(tmp / "a.mp4", ["-f", "lavfi", "-i", "sine=f=440:d=6", "-c:a", "aac", "-frag_duration", "1000000"])


def test_join_orders_fragments_and_drops_repeats(tmp_path: Path) -> None:
    init, frags = _video(tmp_path, "v", "160x120")
    assert len(frags) == 6
    # Playback resumed at 3 s, then the capture went back to 0; fragment 4 was fetched twice.
    chunks = [init, *frags[3:], frags[4], init, *frags[:3]]
    tr = fmp4.read_chunks(chunks)
    assert len(tr.inits) == 1 and len(tr.fragments) == 7
    j = fmp4.join(tr)
    assert [len(f) for _, f in j.runs] == [6] and j.gaps == []
    assert j.seconds == pytest.approx(6, abs=0.15)
    out = fmp4.write_runs(j, tmp_path / "joined.mp4")
    assert out == [tmp_path / "joined.mp4"]
    assert out[0].read_bytes() == init + b"".join(frags)


def test_join_reports_gaps_and_prefers_the_better_quality(tmp_path: Path) -> None:
    lo_init, lo = _video(tmp_path, "lo", "160x120")
    hi_init, hi = _video(tmp_path, "hi", "320x240")
    j = fmp4.join(fmp4.read_chunks([lo_init, lo[0], lo[1], hi_init, hi[1], lo_init, lo[4], lo[5]]))
    assert [(i.pixels, len(f)) for i, f in j.runs] == [(160 * 120, 1), (320 * 240, 1), (160 * 120, 2)]
    assert len(j.gaps) == 1 and j.gaps[0] == pytest.approx((2.0, 2.0), abs=0.15)
    with pytest.raises(ValueError, match="no media"):
        fmp4.join(fmp4.read_chunks([lo_init]))


def _capture(client, chunks: dict[str, list[bytes]]) -> str:  # type: ignore[no-untyped-def]
    tracks = [{"id": "a", "segments": 0}] if "a" in chunks else []
    r = client.post("/api/v1/downloads/ingest", json={"segments": 0, "capture": True, "pageUrl": "https://x.test/ep",
                                                      "title": "Ep", "tracks": tracks})
    assert r.status_code == 200, r.text
    iid = str(r.json()["ingestId"])
    for track, cs in chunks.items():
        for i, c in enumerate(cs):
            r = client.post(f"/api/v1/downloads/ingest/{iid}/segments/{i}?track={track}",
                            json={"dataB64": base64.b64encode(c).decode()})
            assert r.status_code == 200, r.text
    return iid


def _wait(client, job_id: str) -> dict:  # type: ignore[no-untyped-def,type-arg]
    for _ in range(300):
        job = next(j for j in client.get("/api/v1/jobs").json()["jobs"] if str(j["id"]) == job_id)
        if job["status"] in ("done", "failed"):
            return dict(job)
        time.sleep(0.2)
    raise AssertionError("job didn't finish")


def _probe(f: Path) -> list[str]:
    return subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                           "-of", "csv=p=0", str(f)], capture_output=True, text=True, check=True).stdout.split()


def test_capture_is_saved_with_sound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    vi, vf = _video(tmp_path, "v", "160x120")
    ai, af = _audio(tmp_path)
    client, app = make_test_client(tmp_path / "data")
    with client:
        iid = _capture(client, {"v": [vi, *vf[2:], vi, *vf[:3]], "a": [ai + af[0], *af[1:]]})
        res = client.post(f"/api/v1/downloads/ingest/{iid}/end", json={}).json()
        assert _wait(client, res["jobId"])["status"] == "done"
        f = Path(app.state.engine.db.query_one("SELECT local_path FROM media WHERE id=?", (res["mediaId"],))["local_path"])
        out = _probe(f)
        assert "video,160,120" in out and "audio" in out
        assert float(out[-1]) == pytest.approx(6, abs=0.3)


def test_capture_after_a_quality_change_is_re_encoded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    lo_i, lo = _video(tmp_path, "lo", "160x120")
    hi_i, hi = _video(tmp_path, "hi", "320x240")
    client, app = make_test_client(tmp_path / "data")
    with client:
        iid = _capture(client, {"v": [lo_i, *lo[:3], hi_i, *hi[3:]]})
        res = client.post(f"/api/v1/downloads/ingest/{iid}/end", json={}).json()
        assert _wait(client, res["jobId"])["status"] == "done"
        f = Path(app.state.engine.db.query_one("SELECT local_path FROM media WHERE id=?", (res["mediaId"],))["local_path"])
        out = _probe(f)
        assert "video,320,240" in out
        assert float(out[-1]) == pytest.approx(6, abs=0.3)


def test_capture_needs_chunks_and_only_video_and_audio(tmp_path: Path) -> None:
    client, _app = make_test_client(tmp_path / "data")
    with client:
        r = client.post("/api/v1/downloads/ingest", json={"segments": 0, "capture": True, "tracks": [{"id": "s0"}]})
        assert r.status_code == 422
        iid = client.post("/api/v1/downloads/ingest", json={"segments": 0, "capture": True}).json()["ingestId"]
        assert client.post(f"/api/v1/downloads/ingest/{iid}/end", json={}).status_code == 422  # nothing captured


def test_capture_resumes_and_keeps_the_subtitles_you_study(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A capture that stopped half way (tab closed) continues on the same page and stream: the engine says which
    times it has, chunk numbers go on from there; subtitle files in the study/help languages are saved beside it."""
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("LLA_WATCH_FOLDERS", "0")
    vi, vf = _video(tmp_path, "v", "160x120")
    ai, af = _audio(tmp_path)
    client, app = make_test_client(tmp_path / "data")
    srt = b"1\n00:00:01,000 --> 00:00:02,000\nHello\n\n"
    ass = "[Script Info]\nScriptType: v4.00+\n\n[Events]\nFormat: Layer, Start, End, Style, Text\nDialogue: 0,0:00:01.00,0:00:02.00,Default,こんにちは\n".encode()
    with client:
        from app.contracts import Settings

        app.state.engine.settings.update(Settings(targetLangs=["ja"], helpLang="en"))
        subs = [{"id": "s0", "segments": 1, "lang": "en", "name": "English (SRT / Main)", "format": "srt"},
                {"id": "s1", "segments": 1, "lang": "jpn", "name": "Japanese (ASS / Main)", "format": "ass"},
                {"id": "s2", "segments": 1, "lang": "de", "name": "German (ASS / Main)", "format": "ass"}]
        body = {"segments": 0, "capture": True, "pageUrl": "https://x.test/ep#t=3", "title": "Ep", "key": "video/mp4|6",
                "duration": 6.0, "tracks": [{"id": "a", "segments": 0}, *subs]}
        first = client.post("/api/v1/downloads/ingest", json=body).json()
        assert first["tracks"] == {"a": "a", "s0": "s0", "s1": "s1"}  # German: not studied, not the help language
        iid = first["ingestId"]

        def put(track: str, i: int, data: bytes) -> None:
            r = client.post(f"/api/v1/downloads/ingest/{iid}/segments/{i}?track={track}",
                            json={"dataB64": base64.b64encode(data).decode()})
            assert r.status_code == 200, r.text

        for i, c in enumerate([vi, *vf[:3]]):
            put("v", i, c)
        for i, c in enumerate([ai, *af[:3]]):
            put("a", i, c)
        put("s0", 0, srt)
        from app.media import ingest

        (u,) = ingest.unfinished(app.state.engine)
        assert u["capture"] and u["total"] == 6 and 2 <= u["done"] <= 3
        assert client.post("/api/v1/downloads/ingest", json={**body, "key": "video/mp4|7"}).json()["ingestId"] != iid
        again = client.post("/api/v1/downloads/ingest", json={**body, "pageUrl": "https://x.test/ep"}).json()
        assert again["ingestId"] == iid and again["resumed"]
        assert again["received"] == {"v": [0, 1, 2, 3], "a": [0, 1, 2, 3], "s0": [0]}
        assert len(again["covered"]) == 1 and again["covered"][0][0] == pytest.approx(0, abs=0.1)
        assert 2 <= again["covered"][0][1] <= 3.1
        for i, c in enumerate([vi, *vf[2:]], start=4):  # the player fetched fragment 2 again
            put("v", i, c)
        for i, c in enumerate([ai, *af[3:]], start=4):
            put("a", i, c)
        put("s1", 0, ass)
        stalled = client.post("/api/v1/downloads/ingest", json={"segments": 1, "pageUrl": "https://x.test/ep"}).json()
        client.post("/api/v1/downloads/ingest", json={"segments": 1, "pageUrl": "https://x.test/other"})
        res = client.post(f"/api/v1/downloads/ingest/{iid}/end", json={}).json()
        assert "jobId" in res, res
        # the page's stalled in-page download is gone; another page's stays
        left = {x["ingestId"]: x for x in ingest.unfinished(app.state.engine)}
        assert stalled["ingestId"] not in left
        assert sorted((x["pageUrl"], x.get("capture", False)) for x in left.values()) == [
            ("https://x.test/ep#t=3", True), ("https://x.test/other", False)]  # the other stream's capture stays too
        assert _wait(client, res["jobId"])["status"] == "done"
        f = Path(app.state.engine.db.query_one("SELECT local_path FROM media WHERE id=?", (res["mediaId"],))["local_path"])
        assert float(_probe(f)[-1]) == pytest.approx(6, abs=0.3)
        assert sorted(p.name.removeprefix(f.stem) for p in f.parent.glob(f"{f.stem}.*") if p != f) == [".en.srt", ".ja.ass"]


def test_sample_aes_ingest_writes_playlist_and_passes_to_ffmpeg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SAMPLE-AES tracks write local key + playlist files and pass the playlist to ffmpeg."""
    import subprocess

    from app.media import ingest

    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    client, app = make_test_client(tmp_path / "data")
    with client:
        bad = client.post("/api/v1/downloads/ingest", json={
            "segments": 1, "sampleAes": {"playlist": "#EXTM3U\n", "keys": {"../evil": "AAAA"}},
        })
        assert bad.status_code == 422

        pl = "#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI=\"k0.bin\"\n#EXTINF:4.000,\n000000.seg\n#EXT-X-ENDLIST\n"
        key_b64 = base64.b64encode(b"0123456789abcdef").decode()
        beg = client.post("/api/v1/downloads/ingest", json={
            "segments": 1, "sampleAes": {"playlist": pl, "keys": {"k0.bin": key_b64}},
        })
        assert beg.status_code == 200, beg.text
        iid = beg.json()["ingestId"]
        ingest.put(app.state.engine, iid, 0, b"segbytes")

        seen: list[list[str]] = []

        def fake_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
            seen.append(cmd)
            out_path = Path(cmd[-1])
            out_path.write_bytes(b"\x00" * 2048)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(subprocess, "run", fake_run)
        out = tmp_path / "out.mp4"
        ingest.assemble(app.state.engine, iid, out, lambda *_a: None)
        assert len(seen) == 1
        assert "-allowed_extensions" in seen[0] and "-extension_picky" in seen[0]
        assert any(a.endswith("playlist.m3u8") for a in seen[0])
        assert out.exists()


def test_multi_audio_and_webm_capture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Extra audio tracks (a1) and WebM captures (captureStream fallback) assemble cleanly."""
    import subprocess

    from app.media import ingest

    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path / "lib"))
    client, app = make_test_client(tmp_path / "data")
    with client:
        beg = client.post("/api/v1/downloads/ingest", json={
            "segments": 1,
            "tracks": [{"id": "a", "segments": 1, "lang": "ja"}, {"id": "a1", "segments": 1, "lang": "en"}],
        })
        assert beg.status_code == 200, beg.text
        iid = beg.json()["ingestId"]
        ingest.put(app.state.engine, iid, 0, b"v")
        ingest.put(app.state.engine, iid, 0, b"a0", track="a")
        ingest.put(app.state.engine, iid, 0, b"a1", track="a1")

        seen: list[list[str]] = []

        def fake_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
            seen.append(cmd)
            Path(cmd[-1]).write_bytes(b"\x00" * 2048)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(subprocess, "run", fake_run)
        ingest.assemble(app.state.engine, iid, tmp_path / "multi.mp4", lambda *_a: None)
        assert "1:a:0" in seen[0] and "2:a:0" in seen[0]
        assert "language=ja" in seen[0] and "language=en" in seen[0]

        wb = client.post("/api/v1/downloads/ingest", json={"segments": 0, "capture": True, "webm": True})
        assert wb.status_code == 200, wb.text
        wiid = wb.json()["ingestId"]
        ingest.put(app.state.engine, wiid, 0, b"webm0")
        seen.clear()
        ingest.assemble(app.state.engine, wiid, tmp_path / "drm.mp4", lambda *_a: None)
        assert any(a.endswith("stream.webm") for a in seen[0]) and "libx264" in seen[0]
