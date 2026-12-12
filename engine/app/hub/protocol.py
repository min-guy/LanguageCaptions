"""WebSocket protocol: parse client events, run built-ins, dispatch to pluggable handlers."""

from __future__ import annotations

import base64
import binascii
import inspect
import json
import logging
import time
from typing import Any

from fastapi import WebSocket
from pydantic import ValidationError

from app.contracts import (
    PlaybackState,
    WsAudioPcm,
    WsClientEvent,
    WsIngestSegment,
    WsOcrFrame,
    WsPing,
    WsSessionAttach,
    WsSessionPlayback,
)
from app.hub.handlers import BINARY_EVENTS, WsContext, handlers_for
from app.hub.hub import Connection, PendingBinary, Session, SessionHub

log = logging.getLogger("lla.ws")

MAX_BYTES = {"audio.pcm": 1 << 20, "ocr.frame": 5 << 20, "ingest.segment": 32 << 20}
POSITION_PERSIST_INTERVAL_S = 5.0


def error_event(code: str, message: str) -> dict[str, Any]:
    """WebSocket error event."""
    return {"type": "error", "payload": {"code": code, "message": message}}


class WsProtocol:
    """Parses and validates incoming WebSocket frames (JSON + binary pairs)."""
    def __init__(self, engine: Any, ws: WebSocket, conn: Connection) -> None:
        self.engine = engine
        self.hub: SessionHub = engine.hub
        self.ws = ws
        self.conn = conn

    def _ctx(self, session: Session | None) -> WsContext:
        return WsContext(self.engine, self.hub, self.conn, session)

    def _err(self, code: str, message: str) -> None:
        self.conn.send_nowait(error_event(code, message))

    # -- incoming frames --------------------------------------------------------------
    async def on_text(self, text: str) -> None:
        try:
            event = WsClientEvent.model_validate(json.loads(text)).root
        except (json.JSONDecodeError, ValidationError) as exc:
            return self._err("bad_event", f"invalid event: {type(exc).__name__}")
        if self.conn.pending is not None:
            self._err("bad_event", "expected a binary frame; dropped previous envelope")
            self.conn.pending = None
        if isinstance(event, WsSessionPlayback):
            await self._on_playback(event)
        elif isinstance(event, WsSessionAttach):
            await self._on_attach(event)
        elif isinstance(event, WsPing):
            return  # keepalive
        else:
            await self._on_stream_envelope(event)

    async def on_binary(self, data: bytes) -> None:
        pending = self.conn.pending
        self.conn.pending = None
        if pending is None:  # bare binary frame = raw PCM for the attached session
            sid = next(iter(self.conn.sessions), None)
            session = self.hub.get(sid) if sid else None
            if session is None:
                return self._err("no_session", "binary frame without an attached session")
            if len(data) > MAX_BYTES["audio.pcm"]:
                return self._err("too_large", "audio chunk too large")
            seq, self.conn.raw_seq = self.conn.raw_seq, self.conn.raw_seq + 1
            payload = WsAudioPcm.model_validate(
                {"type": "audio.pcm", "payload": {
                    "sessionId": session.id, "seq": seq, "timestampMs": 0,
                    "sampleRate": 16000, "channels": 1, "format": "s16le",
                    "byteLength": len(data)}}
            ).payload
            return await self._dispatch("audio.pcm", session, payload, data)
        if len(data) != pending.expected:
            return self._err(
                "bad_event", f"{pending.type}: expected {pending.expected} bytes, got {len(data)}"
            )
        await self._finish_stream(pending.type, pending.payload, data)

    # -- built-ins --------------------------------------------------------------------
    async def _on_playback(self, event: WsSessionPlayback) -> None:
        state: PlaybackState = event.payload
        session = self.hub.get(state.sessionId)
        if session is None:
            return self._err("unknown_session", f"unknown session {state.sessionId}")
        session.playback = state
        session.last_active = time.time()
        now = time.monotonic()
        if now - session.last_persist >= POSITION_PERSIST_INTERVAL_S:
            session.last_persist = now
            self.engine.media.set_position(session.media.mediaId, state.timeMs)
        # relay to the other clients attached to this session (side panel <-> player host)
        self.hub.publish(event, session.id, exclude=self.conn)
        await self._dispatch("session.playback", session, state, None)

    async def _on_attach(self, event: WsSessionAttach) -> None:
        p = event.payload
        session = self.hub.attach(self.conn, p.sessionId)
        if session is None:
            return self._err("unknown_session", f"unknown session {p.sessionId}")
        self.conn.client_kind = p.clientKind or self.conn.client_kind
        self.conn.host = p.host or self.conn.host
        self.conn.send_nowait(
            {"type": "session.tracks", "payload": {"sessionId": session.id, "tracks": session.tracks}}
        )
        if session.playback is not None:
            self.conn.send_nowait(
                {"type": "session.playback", "payload": session.playback.model_dump(mode="json")}
            )
        await self._dispatch("session.attach", session, p, None)

    async def _on_stream_envelope(self, event: WsAudioPcm | WsOcrFrame | WsIngestSegment) -> None:
        etype, p = event.type, event.payload
        limit = MAX_BYTES[etype]
        b64: str | None = p.dataBase64
        if b64 is not None:
            if len(b64) > limit * 4 // 3 + 8:
                return self._err("too_large", f"{etype} payload too large")
            try:
                data = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                return self._err("bad_event", f"{etype}: invalid base64")
            return await self._finish_stream(etype, p, data)
        length = p.byteLength or 0
        if length > limit:
            return self._err("too_large", f"{etype} payload too large")
        if length == 0:
            return await self._finish_stream(etype, p, b"")
        self.conn.pending = PendingBinary(etype, p, length)

    async def _finish_stream(self, etype: str, payload: Any, data: bytes) -> None:
        session: Session | None = None
        sid = getattr(payload, "sessionId", None)
        if sid is not None:
            session = self.hub.get(sid)
            if session is None:
                return self._err("unknown_session", f"unknown session {sid}")
            session.last_active = time.time()
        await self._dispatch(etype, session, payload, data)

    async def _dispatch(
        self, etype: str, session: Session | None, payload: Any, data: bytes | None
    ) -> None:
        ctx = self._ctx(session)
        for fn in handlers_for(etype):
            try:
                result = fn(ctx, payload, data)
                if inspect.isawaitable(result):
                    await result
            except Exception as exc:
                log.exception("ws handler for %s failed", etype)
                self._err("handler_failed", f"{etype}: {type(exc).__name__}: {exc}")


__all__ = ["BINARY_EVENTS", "WsProtocol", "error_event"]
