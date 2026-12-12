"""The real server (uvicorn, not TestClient) needs a WebSocket implementation installed, or every
extension/desktop WS upgrade is rejected and clients sit in "reconnecting"."""

import uvicorn


def test_uvicorn_has_websocket_support() -> None:
    config = uvicorn.Config(lambda scope, receive, send: None, ws="auto")
    config.load()
    assert config.ws_protocol_class is not None
