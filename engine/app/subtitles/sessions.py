"""Glue between the subtitle pipeline, the store and live sessions.

* `ingest_and_store` runs an upload through the pipeline (with vocab annotation) and saves it.
* `session_tracks` loads every stored track of a media item, aligned + ordered for the panel.
* `refresh_sessions` pushes `session.tracks` to every live session showing that media.
"""

from __future__ import annotations

from typing import Any

from app.contracts import SubtitleTrack, UploadTrackRequest
from app.subtitles.service import SubtitleService
from app.subtitles.stage import StageContext
from app.subtitles.store import load_tracks, order_tracks, save_track, with_translations

_service = SubtitleService()


def help_lang_for(engine: Any, session_help: str | None = None) -> str:
    if session_help:
        return session_help
    try:
        return str(engine.settings.get().helpLang or "en")
    except Exception:  # noqa: BLE001 - settings must never break subtitle processing
        return "en"


def target_langs(engine: Any) -> list[str]:
    try:
        return [str(x) for x in engine.settings.get().targetLangs or []]
    except Exception:  # noqa: BLE001
        return []


def ingest_and_store(
    engine: Any,
    media_id: str,
    upload: UploadTrackRequest | dict[str, Any],
    track_id: str,
    *,
    help_lang: str | None = None,
    record_seen: bool = True,
) -> SubtitleTrack:
    ctx = StageContext(help_lang=help_lang_for(engine, help_lang))
    ctx.data["engine"] = engine
    ctx.data["record_seen"] = record_seen
    track = _service.ingest(upload, track_id=track_id, ctx=ctx)
    save_track(engine.db, media_id, track)
    if track.lang and track.lang != "und":
        engine.db.execute(
            "UPDATE media SET lang=COALESCE(lang, ?) WHERE id=?", (track.lang, media_id)
        )
    return track


def session_tracks(engine: Any, media_id: str, help_lang: str | None = None) -> list[dict[str, Any]]:
    hl = help_lang_for(engine, help_lang)
    tracks = with_translations(load_tracks(engine.db, media_id), hl)
    tracks = order_tracks(tracks, target_langs(engine), hl)
    return [t.model_dump(mode="json", exclude_none=True) for t in tracks]


def refresh_sessions(engine: Any, media_id: str) -> None:
    for session in engine.hub.sessions_for_media(media_id):
        session.tracks = session_tracks(engine, media_id, session.help_lang)
        engine.hub.publish(
            {"type": "session.tracks", "payload": {"sessionId": session.id, "tracks": session.tracks}},
            session_id=session.id,
        )
