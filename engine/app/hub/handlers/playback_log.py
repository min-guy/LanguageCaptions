"""Keeps a short wall-clock → media-time log of each session's playback (for tab-audio alignment, 6E/6F)."""

from __future__ import annotations

from typing import Any

from app.hub import audio_in
from app.hub.handlers import handler


@handler("session.playback")
def log_playback(ctx: Any, payload: Any, data: bytes | None) -> None:
    """Keep the playback timeline of a session (for audio sync, OCR and live ASR timing)."""
    if ctx.session is None:
        return
    audio_in.log_playback(ctx.session.id, float(payload.timeMs), float(payload.rate), bool(payload.paused))
