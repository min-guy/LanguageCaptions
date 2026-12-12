"""7D: count watch time from playback reports."""

from __future__ import annotations

from typing import Any

from app.hub.handlers import handler
from app.learning.activity import on_playback


@handler("session.playback")
def count_watch(ctx: Any, payload: Any, data: bytes | None) -> None:
    """Add played time to today's watch statistics."""
    if ctx.session is not None:
        on_playback(ctx.engine.db, ctx.session.id, float(payload.timeMs), float(payload.rate), bool(payload.paused))
