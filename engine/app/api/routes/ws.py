"""WebSocket /api/v1/ws: auth, session attach, playback, binary/streaming events."""

from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket

from app.api.common import get_ctx
from app.auth import extract_token, ws_subprotocol
from app.hub import Connection
from app.hub.protocol import WsProtocol

router = APIRouter(tags=["ws"])
log = logging.getLogger("lla.ws")


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    import asyncio

    ctx = get_ctx(ws)
    if not ctx.auth.verify(extract_token(ws)):
        await ws.close(code=4401)  # before accept -> HTTP 403 to the client
        return
    await ws.accept(subprotocol=ws_subprotocol(ws))
    ctx.hub.bind_loop(asyncio.get_running_loop())

    conn = Connection(ws.send_json)
    ctx.hub.add_connection(conn)
    writer = asyncio.create_task(conn.writer())
    proto = WsProtocol(ctx, ws, conn)
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("text") is not None:
                await proto.on_text(msg["text"])
            elif msg.get("bytes") is not None:
                await proto.on_binary(msg["bytes"])
    except Exception:
        log.exception("websocket loop failed")
    finally:
        ctx.hub.remove_connection(conn)
        conn.close_queue()
        try:
            await asyncio.wait_for(writer, 1.0)
        except TimeoutError:
            writer.cancel()
        except Exception:  # noqa: BLE001
            writer.cancel()
