import asyncio
import base64
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.common import EngineConfig, make_test_client
from app.contracts import (
    CONTRACT_VERSION,
    ErrorResponse,
    HealthResponse,
    JobsResponse,
    PairResponse,
    Settings,
)
from app.hub import handlers as ws_handlers

P = "/api/v1"
MEDIA = {"media": {"mediaId": "m1", "source": "local", "title": "Ep1"}, "helpLang": "en"}


def fresh(tmp_path: Path) -> tuple[TestClient, object]:
    return make_test_client(tmp_path)


def test_pairing_flow_and_auth(tmp_path: Path) -> None:
    from fastapi import FastAPI

    from app.api.app import create_app

    app: FastAPI = create_app(EngineConfig(data_dir=tmp_path))
    c = TestClient(app)
    ctx = app.state.engine
    assert c.get(f"{P}/settings").status_code == 401
    ErrorResponse.model_validate(c.get(f"{P}/settings").json())
    assert c.get(f"{P}/health").status_code == 200
    bad = c.post(f"{P}/pair", json={"code": "000000" if ctx.auth.code != "000000" else "111111"})
    assert bad.status_code == 403
    ErrorResponse.model_validate(bad.json())
    code = (tmp_path / "pairing_code").read_text(encoding="utf-8").strip()
    assert code == ctx.auth.code
    r = c.post(f"{P}/pair", json={"code": code, "clientKind": "extension"})
    assert r.status_code == 200
    token = PairResponse.model_validate(r.json()).token
    assert c.get(f"{P}/settings", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    # one-time: code rotated
    assert c.post(f"{P}/pair", json={"code": code}).status_code == 403
    # tokens persist across restarts
    c2 = TestClient(create_app(EngineConfig(data_dir=tmp_path)))
    assert c2.get(f"{P}/jobs", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert token not in (tmp_path / "tokens.json").read_text(encoding="utf-8")  # only hashes stored


def test_pair_lockout(tmp_path: Path) -> None:
    c, app = fresh(tmp_path)
    ctx = app.state.engine  # type: ignore[attr-defined]
    wrong = "000000" if ctx.auth.code != "000000" else "111111"
    codes = [c.post(f"{P}/pair", json={"code": wrong}).status_code for _ in range(6)]
    assert codes[:5] == [403] * 5 and codes[5] == 429


def test_health_and_origin_guard(tmp_path: Path) -> None:
    c, _ = fresh(tmp_path)
    h = HealthResponse.model_validate(c.get(f"{P}/health").json())
    assert h.contractVersion == CONTRACT_VERSION and h.offlineMode is False
    ext = "chrome-extension://" + "a" * 32
    r = c.get(f"{P}/health", headers={"Origin": ext})
    assert r.headers["access-control-allow-origin"] == ext
    pre = c.options(
        f"{P}/settings",
        headers={"Origin": ext, "Access-Control-Request-Method": "PUT",
                 "Access-Control-Request-Private-Network": "true"},
    )
    assert pre.status_code == 204
    assert pre.headers["access-control-allow-private-network"] == "true"
    evil = c.get(f"{P}/health", headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    ErrorResponse.model_validate(evil.json())
    assert c.get(f"{P}/health", headers={"Host": "evil.example"}).status_code == 403


def test_error_shapes(tmp_path: Path) -> None:
    c, _ = fresh(tmp_path)
    r = c.post(f"{P}/sessions", json={"nope": 1})
    assert r.status_code == 422
    assert ErrorResponse.model_validate(r.json()).code == "validation_error"
    assert ErrorResponse.model_validate(c.get(f"{P}/missing").json()).code == "not_found"


def test_sessions_and_tracks(tmp_path: Path) -> None:
    c, _ = fresh(tmp_path)
    r = c.post(f"{P}/sessions", json=MEDIA)
    assert r.status_code == 200 and r.json()["mediaId"] == "m1"
    sid = r.json()["sessionId"]
    t = c.post(f"{P}/sessions/{sid}/tracks", json={"format": "srt", "kind": "user_file", "body": "x"})
    assert t.status_code == 200 and t.json()["trackId"]
    assert c.post(f"{P}/sessions/nope/tracks",
                  json={"format": "srt", "kind": "human", "body": "x"}).status_code == 404
    big = {"format": "srt", "kind": "human", "body": "a" * (5 * 1024 * 1024 + 1)}
    assert c.post(f"{P}/sessions/{sid}/tracks", json=big).status_code == 413


def test_settings_roundtrip_and_offline(tmp_path: Path) -> None:
    c, app = fresh(tmp_path)
    s = Settings.model_validate(c.get(f"{P}/settings").json())
    assert s.helpLang == "en" and s.offlineMode is False
    body = {"helpLang": "de", "user": {"theme": "dark"},
            "device": {"selectedModels": {"asr": "m-a"}, "mediaDir": "/x"}}
    out = c.put(f"{P}/settings", json=body).json()
    assert out["helpLang"] == "de" and out["user"] == {"theme": "dark"}
    assert out["device"]["selectedModels"] == {"asr": "m-a"} and out["device"]["mediaDir"] == "/x"
    out = c.put(f"{P}/settings", json={"user": {"theme": None, "fontScale": 2}}).json()
    assert out["user"] == {"fontScale": 2}
    # device profile is its own row, keyed by machine id
    ctx = app.state.engine  # type: ignore[attr-defined]
    assert ctx.device.get_selected_models() == {"asr": "m-a"}
    sid = c.post(f"{P}/sessions", json=MEDIA).json()["sessionId"]
    with c.websocket_connect(f"{P}/ws") as ws:
        ws.send_json({"type": "session.attach", "payload": {"sessionId": sid}})
        ws.receive_json()
        c.put(f"{P}/settings", json={"offlineMode": True})
        ev = ws.receive_json()
        assert ev["type"] == "offline.changed" and ev["payload"]["offlineMode"] is True
    assert c.get(f"{P}/health").json()["offlineMode"] is True
    c.put(f"{P}/settings", json={"offlineMode": False})
    assert c.get(f"{P}/health").json()["offlineMode"] is False


def test_ws_auth_methods(tmp_path: Path) -> None:
    c, _ = fresh(tmp_path)
    anon = TestClient(c.app)
    with pytest.raises(WebSocketDisconnect), anon.websocket_connect(f"{P}/ws"):
        pass
    with anon.websocket_connect(f"{P}/ws?token=test-token"):
        pass
    with anon.websocket_connect(f"{P}/ws", subprotocols=["bearer.test-token"]) as ws:
        assert ws.accepted_subprotocol == "bearer.test-token"
    with pytest.raises(WebSocketDisconnect), anon.websocket_connect(f"{P}/ws?token=wrong"):
        pass


def test_ws_attach_playback_and_binary(tmp_path: Path) -> None:
    c, app = fresh(tmp_path)
    sid = c.post(f"{P}/sessions", json=MEDIA).json()["sessionId"]
    got: list[tuple[str, object, bytes | None]] = []
    ws_handlers.register("audio.pcm", lambda ctx, p, d: got.append(("pcm", p.seq, d)))
    ws_handlers.register("ocr.frame", lambda ctx, p, d: got.append(("ocr", p.seq, d)))

    async def seg(ctx: object, p: object, d: bytes | None) -> None:
        got.append(("seg", p.seq, d))  # type: ignore[attr-defined]

    ws_handlers.register("ingest.segment", seg)
    pcm = {"sessionId": sid, "seq": 0, "timestampMs": 0, "sampleRate": 16000, "channels": 1,
           "format": "s16le"}
    with c.websocket_connect(f"{P}/ws") as ws:
        ws.send_json({"type": "session.playback",
                      "payload": {"sessionId": "zzz", "timeMs": 1, "rate": 1, "paused": True}})
        assert ws.receive_json()["payload"]["code"] == "unknown_session"
        ws.send_json({"type": "session.attach", "payload": {"sessionId": sid, "host": "chrome"}})
        assert ws.receive_json() == {"type": "session.tracks",
                                     "payload": {"sessionId": sid, "tracks": []}}
        ws.send_json({"type": "audio.pcm", "payload": {**pcm, "byteLength": 4}})
        ws.send_bytes(b"\x01\x02\x03\x04")
        ws.send_json({"type": "audio.pcm", "payload": {
            **pcm, "seq": 1, "dataBase64": base64.b64encode(b"ab").decode()}})
        ws.send_json({"type": "ocr.frame", "payload": {
            "sessionId": sid, "seq": 7, "timestampMs": 5, "mime": "image/jpeg", "byteLength": 3}})
        ws.send_bytes(b"jpg")
        ws.send_json({"type": "ingest.segment", "payload": {
            "jobId": "j", "seq": 2, "kind": "video", "byteLength": 2}})
        ws.send_bytes(b"zz")
        ws.send_bytes(b"raw")  # bare binary frame = raw PCM
        ws.send_json({"type": "audio.pcm", "payload": {**pcm, "seq": 9, "byteLength": 5}})
        ws.send_bytes(b"123")  # length mismatch -> error
        assert ws.receive_json()["payload"]["code"] == "bad_event"
        ws.send_json({"type": "session.playback", "payload": {
            "sessionId": sid, "timeMs": 4000, "rate": 1, "paused": False}})
        time.sleep(0.1)
    assert ("pcm", 0, b"\x01\x02\x03\x04") in got and ("pcm", 1, b"ab") in got
    assert ("ocr", 7, b"jpg") in got and ("seg", 2, b"zz") in got
    assert ("pcm", 0, b"raw") in got
    assert app.state.engine.media.get("m1")["last_position_ms"] == 4000  # type: ignore[attr-defined]


def test_ws_job_progress_event(tmp_path: Path) -> None:
    c, app = fresh(tmp_path)
    with c, c.websocket_connect(f"{P}/ws") as ws:
        job = app.state.engine.jobs.enqueue("echo", {"a": 1})  # type: ignore[attr-defined]
        seen = []
        while True:
            ev = ws.receive_json()
            assert ev["type"] == "job.progress" and ev["payload"]["id"] == job.id
            seen.append(ev["payload"]["status"])
            if ev["payload"]["status"] == "done":
                break
    assert seen[-1] == "done"
    jobs = JobsResponse.model_validate(c.get(f"{P}/jobs").json()).jobs
    assert jobs[0].id == job.id and jobs[0].payload == {"a": 1}


def test_hub_publish_global_and_threads(tmp_path: Path) -> None:
    import threading

    c, app = fresh(tmp_path)
    hub = app.state.engine.hub  # type: ignore[attr-defined]
    with c.websocket_connect(f"{P}/ws") as ws:
        t = threading.Thread(target=lambda: hub.publish({"type": "models.changed", "payload": {}}))
        t.start()
        t.join()
        assert ws.receive_json()["type"] == "models.changed"
    assert asyncio.iscoroutinefunction(ws_handlers.discover) is False
