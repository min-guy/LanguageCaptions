"""Phase 6 engine pieces: episode identity (6D), auto-sync (6E), live ASR (6F)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.api.common import make_test_client
from app.subtitles.identity import episode_key, parse_title

SRT = """1
00:00:01,000 --> 00:00:02,000
猫が好きです。
"""


@pytest.mark.parametrize("title,series,ep", [
    ("Spy x Family S01E03 - AnimeSite", "spy x family", 3),
    ("Spy x Family Episode 3 English Sub | watch online free", "spy x family", 3),
    ("间谍过家家 第3集", "间谍过家家", 3),
    ("スパイファミリー 第3話", "スパイファミリー", 3),
    ("스파이 패밀리 3화", "스파이 패밀리", 3),
    ("Dark Folge 3", "dark", 3),
    ("Слово пацана Серия 3 смотреть онлайн", "слово пацана", 3),
    ("Hoa Sơn Tập 3 Vietsub", "hoa sơn", 3),
])
def test_parse_titles(title: str, series: str, ep: int) -> None:
    info = parse_title(title)
    assert (info.series, info.episode) == (series, ep)


def test_mirrors_share_one_media_item(tmp_path: Path) -> None:
    assert episode_key("Show S02E05") == episode_key("Show season 2 episode 5 [1080p]")
    client, _ = make_test_client(tmp_path / "data")
    with client:
        a = client.post("/api/v1/sessions", json={"media": {"mediaId": "site:aaa", "source": "site", "title": "Show Episode 3 - MirrorA"}}).json()["sessionId"]
        r = client.post(f"/api/v1/sessions/{a}/tracks", json={"format": "srt", "lang": "ja", "kind": "human", "body": SRT})
        assert r.status_code in (200, 202), r.text
        import time
        for _ in range(100):
            if client.get("/api/v1/jobs").json()["jobs"] and all(j["status"] == "done" for j in client.get("/api/v1/jobs").json()["jobs"]):
                break
            time.sleep(0.05)
        b = client.post("/api/v1/sessions", json={"media": {"mediaId": "site:bbb", "source": "site", "title": "Show EP 3 | MirrorB"}}).json()
        engine = client.app.state.engine  # type: ignore[attr-defined]
        tracks = engine.hub.get(b["sessionId"]).tracks
        assert any(t["lang"] == "ja" for t in tracks), tracks
        from app.media.identity import canonical

        assert canonical(engine, "site:bbb") == canonical(engine, "site:aaa")


def _speechy_pcm(spans_ms: list[tuple[int, int]], total_ms: int, seed: int = 0) -> bytes:
    import numpy as np

    rng = np.random.default_rng(seed)
    x = rng.normal(0, 0.003, total_ms * 16).astype(np.float32)  # quiet room noise
    for s, e in spans_ms:
        t = np.arange((e - s) * 16) / 16000
        x[s * 16:e * 16] += 0.3 * np.sin(2 * np.pi * 220 * t) * (1 + 0.5 * np.sin(2 * np.pi * 4 * t))
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


CUES = [(1000, 2500), (4000, 5200), (7000, 9500), (12000, 13000), (15500, 18000), (21000, 22500),
        (25000, 27500), (30000, 31000), (33500, 36000), (39000, 40500)]


def test_best_offset_within_300ms() -> None:
    from app.subtitles.sync_sources import activity_from_pcm, activity_from_spans, best_offset

    shift = 1730
    pcm = _speechy_pcm([(s + shift, e + shift) for s, e in CUES], 45000)
    speech = activity_from_pcm(pcm)
    off, conf = best_offset(speech, activity_from_spans([(float(s), float(e)) for s, e in CUES], len(speech)))
    assert abs(off - shift) <= 300 and conf > 0.2


def test_autosync_from_captured_tab_audio(tmp_path: Path) -> None:
    import base64

    from app.hub import audio_in

    shift = -2400  # subtitles are 2.4 s late
    client, _ = make_test_client(tmp_path / "data")
    with client:
        sid = client.post("/api/v1/sessions", json={"media": {"mediaId": "site:x", "source": "site"}}).json()["sessionId"]
        srt = "\n".join(f"{i + 1}\n00:00:{(s - shift) // 1000:02d},{(s - shift) % 1000:03d} --> 00:00:{(e - shift) // 1000:02d},{(e - shift) % 1000:03d}\nline {i}\n"
                        for i, (s, e) in enumerate(CUES))
        tid = client.post(f"/api/v1/sessions/{sid}/tracks", json={"format": "srt", "lang": "ja", "kind": "user_file", "body": srt}).json()["trackId"]
        import time
        engine = client.app.state.engine  # type: ignore[attr-defined]
        for _ in range(100):
            if any(t.get("id") == tid and t.get("cues") for t in engine.hub.get(sid).tracks):
                break
            time.sleep(0.05)
        # media time 0 started playing at wall 1_000_000; audio arrives in 1 s chunks
        audio_in.log_playback(sid, 0, 1.0, False, wall_ms=1_000_000)
        pcm = _speechy_pcm(CUES, 45000, seed=1)
        for k in range(45):
            chunk = pcm[k * 32000:(k + 1) * 32000]
            client.post(f"/api/v1/sessions/{sid}/audio", json={"pcm16kB64": base64.b64encode(chunk).decode(), "startWallMs": 1_000_000 + k * 1000})
        r = client.post(f"/api/v1/sessions/{sid}/autosync", json={"trackId": tid, "method": "captured_audio"})
        assert r.status_code == 200, r.text
        assert abs(r.json()["offsetMs"] - shift) <= 300, r.json()


def test_live_whisper_cues(tmp_path: Path) -> None:
    import base64
    import time

    from app.ai import runtime
    from app.hub import audio_in

    def fake_asr(path: str, lang: str | None, **_: object) -> dict:
        import wave
        with wave.open(path) as w:
            dur = w.getnframes() / 16000
        return {"segments": [{"start": 0.0, "end": dur, "text": f"台詞 {dur:.1f}"}]}

    runtime.set_override("asr", fake_asr)
    try:
        client, _ = make_test_client(tmp_path / "data")
        with client:
            sid = client.post("/api/v1/sessions", json={"media": {"mediaId": "site:live", "source": "site"}}).json()["sessionId"]
            assert client.post(f"/api/v1/sessions/{sid}/live", json={"on": True, "lang": "ja"}).json()["running"]
            audio_in.log_playback(sid, 60_000, 1.0, False, wall_ms=2_000_000)
            pcm = _speechy_pcm([(500, 2000), (3000, 4500)], 6000, seed=3)
            for k in range(12):
                client.post(f"/api/v1/sessions/{sid}/audio", json={"pcm16kB64": base64.b64encode(pcm[k * 16000:(k + 1) * 16000]).decode(), "startWallMs": 2_000_000 + k * 500})
            from app.ai import live_asr
            for _ in range(100):
                if live_asr.status(sid)["cues"] >= 2:
                    break
                time.sleep(0.05)
            lt = live_asr._live[sid]
            starts = [c["startMs"] for c in lt.cues]
            assert len(starts) == 2 and abs(starts[0] - 60_500) <= 100 and abs(starts[1] - 63_000) <= 100, lt.cues
            r = client.post(f"/api/v1/sessions/{sid}/live", json={"on": False}).json()
            assert r == {"running": False, "cues": 2}
    finally:
        runtime.set_override("asr", None)


def test_captured_stream_download_with_headers(tmp_path: Path) -> None:
    """6J strategy 2: an HLS stream that needs the captured Referer downloads and links to the online item."""
    import functools
    import http.server
    import subprocess
    import threading
    import time

    src = tmp_path / "hls"
    src.mkdir()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=4:s=160x120:r=10",
                    "-f", "lavfi", "-i", "sine=d=4", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    "-f", "hls", "-hls_time", "1", "-hls_list_size", "0", str(src / "index.m3u8")], check=True)

    class H(http.server.SimpleHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.headers.get("Referer") != "https://mirror.example/ep3":
                self.send_error(403)
                return
            super().do_GET()

        def log_message(self, *a: object) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=str(src)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/index.m3u8"
    try:
        client, _ = make_test_client(tmp_path / "data")
        with client:
            client.post("/api/v1/sessions", json={"media": {"mediaId": "site:ep3", "source": "site", "title": "Show EP 3"}})
            r = client.post("/api/v1/downloads", json={"strategy": "captured", "streamUrl": url, "pageUrl": "https://mirror.example/ep3",
                                                       "headers": {"Referer": "https://mirror.example/ep3"}, "mediaId": "site:ep3"})
            assert r.status_code == 200, r.text
            job_id = r.json()["jobId"]
            for _ in range(600):
                j = next(x for x in client.get("/api/v1/jobs").json()["jobs"] if x["id"] == job_id)
                if j["status"] in ("done", "failed"):
                    break
                time.sleep(0.1)
            assert j["status"] == "done", j
            engine = client.app.state.engine  # type: ignore[attr-defined]
            from app.media.identity import canonical

            mid = r.json()["mediaId"]
            assert canonical(engine, mid) == canonical(engine, "site:ep3")
            row = engine.db.query_one("SELECT local_path FROM media WHERE id=?", (mid,))
            assert row and Path(row["local_path"]).stat().st_size > 1000
    finally:
        srv.shutdown()


def test_ocr_track_from_frames(tmp_path: Path) -> None:
    import base64
    import subprocess

    from app.hub import audio_in
    from app.subtitles.ocr_track import OcrTrack

    def png(text: str) -> bytes:
        out = tmp_path / "f.png"
        vf = f"drawtext=text='{text}':fontcolor=white:fontsize=36:x=(w-tw)/2:y=40" if text else "null"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=640x120",
                        "-vf", vf, "-frames:v", "1", str(out)], check=True)
        return out.read_bytes()

    client, _ = make_test_client(tmp_path / "data")
    with client:
        sid = client.post("/api/v1/sessions", json={"media": {"mediaId": "site:hs", "source": "site"}}).json()["sessionId"]
        audio_in.log_playback(sid, 10_000, 1.0, False, wall_ms=5_000_000)
        frames = [("I like cats", 0), ("I like cats", 1000), ("It is raining today", 2000), ("It is raining today", 3000), ("", 4000)]
        cache: dict[str, str] = {}
        for text, dt in frames:
            b64 = cache.setdefault(text, base64.b64encode(png(text)).decode())
            r = client.post(f"/api/v1/sessions/{sid}/ocr-frame", json={"imageB64": b64, "wallMs": 5_000_000 + dt, "lang": "en"})
            assert r.status_code == 200, r.text
        assert client.post(f"/api/v1/sessions/{sid}/ocr-stop").json()["cues"] == 2
    t = OcrTrack.__new__(OcrTrack)
    assert t is not None
    from app.subtitles.ocr_track import same_text

    assert same_text("I like cats.", "I like cats") and not same_text("I like cats", "It is raining")


def test_ingest_strategy3_disguised_ts(tmp_path: Path) -> None:
    import base64
    import subprocess
    import time

    from app.media.ingest import strip_prefix

    src = tmp_path / "src.ts"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-t", "3", "-c:v", "libx264", "-g", "10", "-c:a", "aac",
                    "-f", "segment", "-segment_time", "1", "-segment_format", "mpegts", str(tmp_path / "seg%d.ts")], check=True)
    segs = sorted(tmp_path.glob("seg*.ts"))
    assert len(segs) >= 2 and src is not None
    png_junk = b"\x89PNG\r\n\x1a\n" + b"\0" * 120  # disguise prefix
    assert strip_prefix(png_junk + segs[0].read_bytes()) == segs[0].read_bytes()
    client, _ = make_test_client(tmp_path / "data")
    with client:
        iid = client.post("/api/v1/downloads/ingest", json={"segments": len(segs), "pageUrl": "https://x.test/ep1", "title": "Ep 1"}).json()["ingestId"]
        assert client.post(f"/api/v1/downloads/ingest/{iid}/end", json={}).status_code == 422  # missing segments
        for i, p in enumerate(segs):
            r = client.post(f"/api/v1/downloads/ingest/{iid}/segments/{i}", json={"dataB64": base64.b64encode(png_junk + p.read_bytes()).decode()})
            assert r.status_code == 200, r.text
        res = client.post(f"/api/v1/downloads/ingest/{iid}/end", json={}).json()
        for _ in range(100):
            job = next(j for j in client.get("/api/v1/jobs").json()["jobs"] if str(j["id"]) == res["jobId"])
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.2)
        assert job["status"] == "done", job
        media = client.get(f"/api/v1/media/{res['mediaId']}").json()
        assert media.get("durationMs", 0) >= 2000 or media.get("localPath")


def test_ocr_finds_the_subtitle_band(tmp_path: Path) -> None:
    """Subtitles at the top, a fixed caption at the bottom: the band that keeps changing is found, reported,
    and later frames are read only there."""
    import base64
    import subprocess

    from app.hub import audio_in

    def png(text: str) -> bytes:
        out = tmp_path / "f.png"
        vf = ("drawtext=text='CHANNEL SEVEN':fontcolor=white:fontsize=30:x=(w-tw)/2:y=300,"
              f"drawtext=text='{text}':fontcolor=white:fontsize=32:x=(w-tw)/2:y=24")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=640x360",
                        "-vf", vf, "-frames:v", "1", str(out)], check=True)
        return out.read_bytes()

    client, _ = make_test_client(tmp_path / "data")
    with client:
        sid = client.post("/api/v1/sessions", json={"media": {"mediaId": "site:top", "source": "site"}}).json()["sessionId"]
        audio_in.log_playback(sid, 10_000, 1.0, False, wall_ms=5_000_000)
        texts = ["I like cats", "It is raining today", "Where are you going", "See you tomorrow", "Good morning"]
        results = []
        for i, text in enumerate(texts):
            b64 = base64.b64encode(png(text)).decode()
            r = client.post(f"/api/v1/sessions/{sid}/ocr-frame", json={"imageB64": b64, "wallMs": 5_000_000 + i * 1000, "lang": "en"})
            assert r.status_code == 200, r.text
            results.append(r.json())
        region = results[-1]["region"]
        assert region and region["y"] < 0.1 and region["y"] + region["h"] < 0.4, region
        assert results[-1]["text"] == "Good morning"  # the bottom caption is outside the band
        assert results[0]["region"] is None
