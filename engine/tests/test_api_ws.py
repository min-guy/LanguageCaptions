from fastapi.testclient import TestClient

from app.api.app import create_app

client = TestClient(create_app())


def test_playback_echo() -> None:
    msg = {
        "type": "session.playback",
        "payload": {"sessionId": "s1", "timeMs": 1234, "rate": 1.0, "paused": False},
    }
    with client.websocket_connect("/api/v1/ws") as ws:
        ws.send_json(msg)
        assert ws.receive_json() == msg


def test_unknown_type_rejected() -> None:
    with client.websocket_connect("/api/v1/ws") as ws:
        ws.send_json({"type": "nope", "payload": {}})
        assert ws.receive_json()["type"] == "error"
        ws.send_text("not json")
        assert ws.receive_json()["type"] == "error"
