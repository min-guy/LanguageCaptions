"""Session hub: study sessions, WebSocket connections and event routing between engine and clients."""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from app.contracts import MediaRef, PlaybackState

Event = dict[str, Any]
SEND_QUEUE_MAX = 2000
SESSION_IDLE_TTL_S = 6 * 3600


def to_event(event: BaseModel | Event) -> Event:
    """Event model or dict → plain dict for sending."""
    if isinstance(event, BaseModel):
        return event.model_dump(mode="json", exclude_none=True)
    return event


@dataclass
class PendingBinary:
    """A WebSocket event waiting for its binary attachment."""
    type: str
    payload: Any
    expected: int


class Connection:
    """One WebSocket client. Outgoing events go through a bounded queue drained by a writer
    task, so broadcasting never blocks on a slow client."""

    def __init__(self, send_json: Callable[[Event], Awaitable[None]]) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.sessions: set[str] = set()
        self.client_kind: str | None = None
        self.host: str | None = None
        self.pending: PendingBinary | None = None
        self.raw_seq = 0
        self.dropped = 0
        self._send_json = send_json
        self._loop = asyncio.get_running_loop()
        self._queue: asyncio.Queue[Event | None] = asyncio.Queue(SEND_QUEUE_MAX)

    def send_nowait(self, event: Event) -> None:
        """Queue an event; safe from any thread or event loop (each connection owns its loop)."""
        try:
            running: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._loop:
            self._put(event)
        elif not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._put, event)

    def _put(self, event: Event) -> None:
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            self.dropped += 1

    def close_queue(self) -> None:
        try:
            self._queue.put_nowait(None)
        except asyncio.QueueFull:
            self._queue.get_nowait()
            self._queue.put_nowait(None)

    async def writer(self) -> None:
        while True:
            event = await self._queue.get()
            if event is None:
                return
            await self._send_json(event)


@dataclass
class Session:
    """A study session: one media item open in a tab or player, with its tracks and subscribers."""
    id: str
    media: MediaRef
    help_lang: str | None = None
    playback: PlaybackState | None = None
    tracks: list[dict[str, Any]] = field(default_factory=list)  # SubtitleTrack JSON, set by 2D
    raw_tracks: dict[str, Any] = field(default_factory=dict)  # trackId -> UploadTrackRequest
    subscribers: set[Connection] = field(default_factory=set)
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    last_persist: float = 0.0


SessionHook = Callable[[Session], None]
# (engine ctx, session, UploadTrackRequest, trackId) -> jobId | None; set by the subtitle service (2D)
TrackProcessor = Callable[[Any, Session, Any, str], str | None]
# (engine ctx, session, AutosyncRequest) -> AutosyncResponse; set by auto-sync (6E)
AutosyncHandler = Callable[[Any, Session, Any], Any]


class SessionHub:
    """Holds sessions and WebSocket connections; routes events to subscribers."""
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, Session] = {}
        self._connections: set[Connection] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.on_session_created: list[SessionHook] = []
        self.on_session_closed: list[SessionHook] = []
        self.track_processors: list[TrackProcessor] = []
        self.autosync_handler: AutosyncHandler | None = None

    # -- loop / threading -------------------------------------------------------------
    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    # -- sessions ---------------------------------------------------------------------
    def create_session(self, media: MediaRef, help_lang: str | None = None) -> Session:
        self._prune()
        s = Session(id=uuid.uuid4().hex, media=media, help_lang=help_lang)
        with self._lock:
            self._sessions[s.id] = s
        for hook in list(self.on_session_created):
            hook(s)
        return s

    def get(self, session_id: str) -> Session | None:
        with self._lock:
            return self._sessions.get(session_id)

    def sessions(self) -> list[Session]:
        with self._lock:
            return list(self._sessions.values())

    def sessions_for_media(self, media_id: str) -> list[Session]:
        return [s for s in self.sessions() if s.media.mediaId == media_id]

    def close_session(self, session_id: str) -> None:
        with self._lock:
            s = self._sessions.pop(session_id, None)
        if s:
            for conn in list(s.subscribers):
                conn.sessions.discard(session_id)
            for hook in list(self.on_session_closed):
                hook(s)

    def _prune(self) -> None:
        cutoff = time.time() - SESSION_IDLE_TTL_S
        for s in self.sessions():
            if not s.subscribers and s.last_active < cutoff:
                self.close_session(s.id)

    # -- connections ------------------------------------------------------------------
    def add_connection(self, conn: Connection) -> None:
        with self._lock:
            self._connections.add(conn)

    def remove_connection(self, conn: Connection) -> None:
        with self._lock:
            self._connections.discard(conn)
            for s in self._sessions.values():
                s.subscribers.discard(conn)
        conn.sessions.clear()

    def connections(self) -> list[Connection]:
        with self._lock:
            return list(self._connections)

    def attach(self, conn: Connection, session_id: str) -> Session | None:
        with self._lock:
            s = self._sessions.get(session_id)
            if s is None:
                return None
            s.subscribers.add(conn)
            s.last_active = time.time()
            conn.sessions.add(session_id)
            return s

    # -- publishing (thread-safe) -----------------------------------------------------
    def publish(
        self,
        event: BaseModel | Event,
        session_id: str | None = None,
        exclude: Connection | None = None,
    ) -> None:
        """Send an engine->client event to a session's subscribers, or to every connection
        when `session_id` is None. Safe to call from any thread."""
        ev = to_event(event)
        loop = self._loop
        if loop is None:
            return  # no WS client has ever connected
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._dispatch(ev, session_id, exclude)
        elif not loop.is_closed():
            loop.call_soon_threadsafe(self._dispatch, ev, session_id, exclude)

    def _dispatch(self, ev: Event, session_id: str | None, exclude: Connection | None) -> None:
        with self._lock:
            if session_id is None:
                targets = list(self._connections)
            else:
                s = self._sessions.get(session_id)
                targets = list(s.subscribers) if s else []
        for conn in targets:
            if conn is not exclude:
                conn.send_nowait(ev)
