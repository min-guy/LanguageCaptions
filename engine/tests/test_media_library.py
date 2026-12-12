"""3A/3G: local media import → process_media job → stored tracks, playback stream, sessions."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.common import make_test_client
from app.media import transcode

ASS = """[Script Info]
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.50,0:00:02.00,Default,,0,0,0,,{\\b1}猫が好きです。
Dialogue: 0,0:00:02.50,0:00:04.00,Default,,0,0,0,,今日は雨が降っています。
"""

SRT_EN = """1
00:00:00,500 --> 00:00:02,000
I like cats.

2
00:00:02,500 --> 00:00:04,000
It is raining today.
"""


@pytest.fixture(scope="module")
def mkv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    d = tmp_path_factory.mktemp("lib")
    ass = d / "subs.ass"
    ass.write_text(ASS, "utf-8")
    out = d / "Show.S01E02.mkv"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=5:s=160x120:r=10",
         "-f", "lavfi", "-i", "sine=f=440:d=5", "-i", str(ass),
         "-map", "0:v", "-map", "1:a", "-map", "2:s", "-c:v", "libx264", "-preset", "ultrafast",
         "-c:a", "ac3", "-c:s", "ass", "-metadata:s:s:0", "language=jpn", "-shortest", str(out)],
        check=True,
    )
    (d / "Show.S01E02.en.srt").write_text(SRT_EN, "utf-8")
    return out


def _wait_job(client: TestClient, job_id: str, timeout: float = 60) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        jobs = {j["id"]: j for j in client.get("/api/v1/jobs").json()["jobs"]}
        j = jobs.get(job_id)
        if j and j["status"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_probe_and_plan(mkv: Path) -> None:
    p = transcode.probe(mkv)
    assert p.video_codec == "h264" and p.audio_codec == "ac3"
    assert p.subtitles and p.subtitles[0].lang == "ja" and p.subtitles[0].text
    plan = transcode.plan_playback(p, nvenc=False)
    assert plan.action == "transcode" and plan.video == "copy" and plan.audio == "aac"


def test_import_process_and_stream(tmp_path: Path, mkv: Path) -> None:
    client, app = make_test_client(tmp_path / "data")
    with client:
        r = client.post("/api/v1/media/import", json={"path": str(mkv)})
        assert r.status_code == 200, r.text
        media_id, job_id = r.json()["mediaId"], r.json()["jobId"]
        job = _wait_job(client, job_id)
        assert job["status"] == "done", job

        detail = client.get(f"/api/v1/media/{media_id}").json()
        assert detail["media"]["episode"] == "S01E02"
        langs = [t["lang"] for t in detail["tracks"]]
        assert langs[0] == "ja" and "en" in langs
        ja = detail["tracks"][0]
        assert ja["cues"][0]["text"] == "猫が好きです。"
        assert ja["cues"][0]["translation"] == "I like cats."
        assert any(t.get("lemmaId") for t in ja["cues"][0]["tokens"])

        info = client.get(f"/api/v1/media/{media_id}/playback").json()
        assert info["status"] == "ready" and info["streamPath"]
        token = "test-token"
        s = TestClient(app).get(f"{info['streamPath']}?token={token}", headers={"Range": "bytes=0-99"})
        assert s.status_code == 206 and len(s.content) == 100
        assert s.headers["content-type"] == "video/mp4"
        assert TestClient(app).get(info["streamPath"]).status_code == 401

        # a session for this media starts with the stored tracks
        sid = client.post("/api/v1/sessions", json={"media": detail["media"]}).json()["sessionId"]
        with client.websocket_connect("/api/v1/ws") as ws:
            ws.send_json({"type": "session.attach", "payload": {"sessionId": sid}})
            ev = ws.receive_json()
            assert ev["type"] == "session.tracks" and ev["payload"]["tracks"][0]["lang"] == "ja"

        lst = client.get("/api/v1/media").json()
        assert lst["total"] == 1 and lst["items"][0]["comprehension"]["score"] == 0

        # re-import of an unchanged file queues nothing
        again = client.post("/api/v1/media/import", json={"path": str(mkv)}).json()
        assert again == {"mediaId": media_id}


def test_upload_track_to_session(tmp_path: Path) -> None:
    client, _ = make_test_client(tmp_path / "data")
    with client:
        media = {"mediaId": "web-1", "source": "site", "title": "x"}
        sid = client.post("/api/v1/sessions", json={"media": media}).json()["sessionId"]
        r = client.post(f"/api/v1/sessions/{sid}/tracks",
                        json={"format": "srt", "lang": "en", "kind": "human", "body": SRT_EN})
        assert r.status_code == 200, r.text
        assert _wait_job(client, r.json()["jobId"])["status"] == "done"
        detail = client.get("/api/v1/media/web-1").json()
        assert detail["tracks"][0]["cues"][1]["text"] == "It is raining today."


def test_spoken_language_is_set_per_media(tmp_path: Path) -> None:
    from app.subtitles.sessions import spoken_lang

    client, app = make_test_client(tmp_path / "data")
    with client:
        engine = app.state.engine
        client.post("/api/v1/sessions", json={"media": {"mediaId": "web-2", "source": "site", "title": "y"}})
        assert spoken_lang(engine, "web-2") is None
        assert client.put("/api/v1/media/web-2/lang", json={"lang": "de"}).json() == {"lang": "de"}
        assert spoken_lang(engine, "web-2") == "de"
        assert spoken_lang(engine, "web-2", "ko") == "ko"
        assert client.put("/api/v1/media/nope/lang", json={"lang": "de"}).status_code == 404


def test_import_folder_of_ten_and_watch(tmp_path: Path, mkv: Path) -> None:
    import shutil

    folder = tmp_path / "season"
    folder.mkdir()
    for i in range(1, 11):
        shutil.copy(mkv, folder / f"Show.S01E{i:02d}.mkv")
    client, app = make_test_client(tmp_path / "data")
    with client:
        r = client.post("/api/v1/media/import-folder", json={"path": str(folder)})
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert len(items) == 10
        for it in items:
            assert _wait_job(client, it["jobId"], timeout=120)["status"] == "done"
        assert client.get("/api/v1/media").json()["total"] == 10
        # watch folder picks up a new file
        shutil.copy(mkv, folder / "Show.S01E11.mkv")
        client.put("/api/v1/settings", json={"user": {"library": {"watchFolders": [str(folder)]}}})
        assert app.state.engine.extras["folder_watcher"].scan_once() == 1


def test_phase3_offline_study_loop(tmp_path: Path, mkv: Path) -> None:
    """Phase 3 exit (engine side): watch → look up → mine → review a local file, Offline mode on."""
    client, _app = make_test_client(tmp_path / "data")
    with client:
        client.put("/api/v1/settings", json={"offlineMode": True, "helpLang": "en", "targetLangs": ["ja"]})
        assert client.get("/api/v1/health").json()["offlineMode"] is True
        r = client.post("/api/v1/media/import", json={"path": str(mkv)}).json()
        assert _wait_job(client, r["jobId"])["status"] == "done"
        detail = client.get(f"/api/v1/media/{r['mediaId']}").json()
        cue = detail["tracks"][0]["cues"][0]
        idx = next(i for i, t in enumerate(cue["tokens"]) if t["isWord"])
        look = client.post("/api/v1/lookup", json={"lang": "ja", "cueText": cue["text"], "tokenIndex": idx,
                                                   "helpLang": "en"})
        assert look.status_code == 200, look.text
        lemma_id = look.json()["token"]["lemmaId"]
        card = client.post("/api/v1/cards", json={
            "template": "sentence", "sentence": cue["text"], "translation": cue.get("translation"),
            "media": detail["media"], "startMs": cue["startMs"], "endMs": cue["endMs"], "lemmaId": lemma_id})
        assert card.status_code == 200, card.text
        assert card.json()["card"]["audioPath"]
        nxt = client.get("/api/v1/review/next?lang=ja").json()
        assert nxt["card"]["id"] == card.json()["card"]["id"]
        ans = client.post(f"/api/v1/review/{nxt['card']['id']}", json={"rating": "good"})
        assert ans.status_code == 200, ans.text
        vocab = client.get("/api/v1/vocab?lang=ja&state=learning").json()
        assert any(v["lemmaId"] == lemma_id for v in vocab["items"])
