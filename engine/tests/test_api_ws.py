from fastapi.testclient import TestClient

from app.api.app import create_app

H = {"Authorization": "Bearer test-token"}
client = TestClient(create_app(), headers=H)


def _session() -> str:
    r = client.post("/api/v1/sessions", json={"media": {"mediaId": "m1", "source": "local"}})
    return str(r.json()["sessionId"])


def test_unknown_type_rejected() -> None:
    with client.websocket_connect("/api/v1/ws") as ws:
        ws.send_json({"type": "nope", "payload": {}})
        assert ws.receive_json()["type"] == "error"
        ws.send_text("not json")
        assert ws.receive_json()["type"] == "error"


def test_playback_relayed_to_other_subscribers() -> None:
    sid = _session()
    msg = {
        "type": "session.playback",
        "payload": {"sessionId": sid, "timeMs": 1234, "rate": 1.0, "paused": False},
    }
    attach = {"type": "session.attach", "payload": {"sessionId": sid}}
    with client.websocket_connect("/api/v1/ws") as a, client.websocket_connect("/api/v1/ws") as b:
        a.send_json(attach)
        assert a.receive_json()["type"] == "session.tracks"
        b.send_json(attach)
        assert b.receive_json()["type"] == "session.tracks"
        b.send_json(msg)
        assert a.receive_json() == msg
