"""Process one uploaded subtitle track (from the extension or a dropped file) for a media item."""

from __future__ import annotations

from typing import Any

KIND = "process_track"


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.subtitles.sessions import ingest_and_store, refresh_sessions

    engine = ctx.engine
    ctx.progress(0.1, "Parsing subtitles")
    track = ingest_and_store(
        engine, payload["mediaId"], payload["upload"], payload["trackId"],
        help_lang=payload.get("helpLang"),
    )
    ctx.progress(0.9, "Updating sessions")
    refresh_sessions(engine, payload["mediaId"])
    return {"trackId": track.id, "lang": track.lang, "cues": len(track.cues or [])}
