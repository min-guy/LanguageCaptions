"""WebSocket /api/v1/ws stub: echoes session.playback, rejects the rest."""

from __future__ import annotations

import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.contracts import WsClientEvent, WsSessionPlayback

router = APIRouter(tags=["ws"])


def _error(message: str) -> dict[str, object]:
    return {"type": "error", "payload": {"code": "bad_event", "message": message}}


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    try:
        while True:
            text = await ws.receive_text()
            try:
                event = WsClientEvent.model_validate(json.loads(text)).root
            except (json.JSONDecodeError, ValidationError) as exc:
                await ws.send_json(_error(f"invalid event: {type(exc).__name__}"))
                continue
            if isinstance(event, WsSessionPlayback):
                await ws.send_json(event.model_dump(mode="json", exclude_none=True))
            else:
                await ws.send_json(_error(f"unsupported event: {event.type}"))
    except WebSocketDisconnect:
        return
