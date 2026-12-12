"""Pluggable WebSocket event handlers.

Other workstreams add handlers for client events (`audio.pcm`, `ocr.frame`, `ingest.segment`,
and optionally `session.playback` / `session.attach` as observers) in either of two ways:

* call `register("audio.pcm", fn)` / use `@handler("audio.pcm")` from any module that is imported
  at startup, or
* drop a module into this package (`app/hub/handlers/<name>.py`); every submodule is imported
  automatically by `discover()` and may use the decorator at import time.

A handler is `fn(ctx: WsContext, payload: <event payload model>, data: bytes | None)`; sync or
async. `data` holds the decoded binary body for audio/ocr/ingest events. Handlers run inline, in
arrival order, on the event loop: keep them quick or hand work off to a thread/job. An exception
in a handler is logged and reported to the client as an `error` event; it never closes the socket.
"""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from app.hub.hub import Connection, Session, SessionHub

BINARY_EVENTS = ("audio.pcm", "ocr.frame", "ingest.segment")


@dataclass
class WsContext:
    """What a WebSocket handler gets: engine, connection, session lookup."""
    engine: Any  # app.api.common.EngineContext
    hub: SessionHub
    connection: Connection
    session: Session | None  # None for events without a session (ingest.segment)

    def publish(self, event: Any, to_session: bool = True) -> None:
        """Publish an engine->client event to this session's subscribers (or everyone)."""
        self.hub.publish(event, self.session.id if (to_session and self.session) else None)


Handler = Callable[[WsContext, Any, bytes | None], Awaitable[None] | None]

_handlers: dict[str, list[Handler]] = {}
_discovered = False


def register(event_type: str, fn: Handler) -> Handler:
    """Register a handler for a WebSocket event type."""
    _handlers.setdefault(event_type, []).append(fn)
    return fn


def handler(event_type: str) -> Callable[[Handler], Handler]:
    """Decorator form of register()."""
    def deco(fn: Handler) -> Handler:
        return register(event_type, fn)

    return deco



def handlers_for(event_type: str) -> list[Handler]:
    """Handlers registered for an event type."""
    discover()
    return list(_handlers.get(event_type, []))


def discover() -> None:
    """Import every module in app/hub/handlers so their decorators run."""
    global _discovered
    if _discovered:
        return
    _discovered = True
    for info in pkgutil.iter_modules(__path__):
        if not info.name.startswith("_"):
            importlib.import_module(f"{__name__}.{info.name}")
