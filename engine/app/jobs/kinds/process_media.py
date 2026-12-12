"""Process a local media file: probe, embedded/sidecar subtitles → pipeline → store, playback cache."""

from __future__ import annotations

from pathlib import Path
from typing import Any

KIND = "process_media"


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.media.library import process_media

    return process_media(
        ctx.engine, payload["mediaId"], Path(payload["path"]),
        progress=lambda f, m: (ctx.check_cancelled(), ctx.progress(f, m)),
    )
