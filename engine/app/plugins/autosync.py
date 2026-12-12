"""Register the 6E auto-sync handler on the session hub."""

from __future__ import annotations

from typing import Any


def setup(ctx: Any) -> None:
    from app.subtitles.sync_sources import handle

    ctx.hub.autosync_handler = handle
