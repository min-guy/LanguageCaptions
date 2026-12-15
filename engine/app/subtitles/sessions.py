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
    """Help language for a session (session override or settings)."""
    if session_help:
        return session_help
    try:
        return str(engine.settings.get().helpLang or "en")
    except Exception:  # noqa: BLE001 - settings must never break subtitle processing
        return "en"


def spoken_lang(engine: Any, media_id: str, explicit: str | None = None) -> str | None:
    """Language spoken in a media item: the caller's choice, else the stored media language, else unknown."""
    if explicit:
        return explicit
    row = engine.db.query_one("SELECT lang FROM media WHERE id=?", (media_id,))
    return str(row["lang"]) if row and row["lang"] else None


def target_langs(engine: Any) -> list[str]:
    """Languages the user is learning."""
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
    """Parse, process and store an uploaded/captured track; returns the stored track."""
    ctx = StageContext(help_lang=help_lang_for(engine, help_lang))
    ctx.data["engine"] = engine
    ctx.data["record_seen"] = record_seen
    track = _service.ingest(upload, track_id=track_id, ctx=ctx)
    from app.subtitles.dedupe import drop, same_as

    dup = same_as(engine.db, media_id, track.id, str(track.lang), str(track.kind), [c.text for c in track.cues or []])
    if dup:  # the same subtitles again (page visited again): keep the stored copy only
        drop(engine.db, track.id)
        return next((t for t in load_tracks(engine.db, media_id) if t.id == dup), track)
    save_track(engine.db, media_id, track)
    if ctx.data.get("needs_translation") and auto_translate(engine):
        queue_translation(engine, media_id, str(ctx.data["needs_translation"]))
    if track.lang and track.lang != "und":
        engine.db.execute(
            "UPDATE media SET lang=COALESCE(lang, ?) WHERE id=?", (track.lang, media_id)
        )
    return track


def auto_translate(engine: Any) -> bool:
    """Pre-translate automatically when an MT model is installed (setting `user.autoTranslate`)."""
    try:
        user = engine.settings.get().user or {}
    except Exception:  # noqa: BLE001
        user = {}
    if isinstance(user, dict) and user.get("autoTranslate") is False:
        return False
    try:
        from app.ai.runtime import ModelUnavailable, _overrides, model_for

        if "mt" in _overrides:
            return True
        model_for("mt")
        return True
    except ModelUnavailable:
        return False
    except Exception:  # noqa: BLE001
        return False


def queue_translation(engine: Any, media_id: str, tgt: str) -> str | None:
    """Queue machine translation of a media item into tgt (once)."""
    running = engine.db.query_one(
        "SELECT id FROM job WHERE kind='translate' AND media_id=? AND status IN ('queued','running')",
        (media_id,),
    )
    if running:
        return str(running["id"])
    return str(engine.jobs.enqueue("translate", {"mediaId": media_id, "tgt": tgt}, media_id=media_id).id)


def group_tracks(engine: Any, media_id: str) -> list[Any]:
    """Stored tracks of a media item and of everything linked to it (e.g. a download and the page it came from:
    the site's subtitles belong to the downloaded file too)."""
    from app.media.identity import group

    seen: set[str] = set()
    raw = []
    for mid in [media_id, *[g for g in group(engine, media_id) if g != media_id]]:
        for t in load_tracks(engine.db, mid):
            if t.id not in seen:
                seen.add(t.id)
                raw.append(t)
    return raw


def session_tracks(engine: Any, media_id: str, help_lang: str | None = None) -> list[dict[str, Any]]:
    """Tracks to show for a media item (its whole identity group), best first."""
    hl = help_lang_for(engine, help_lang)
    raw = group_tracks(engine, media_id)
    tracks = with_translations(raw, hl)
    tracks = order_tracks(tracks, target_langs(engine), hl)
    return [t.model_dump(mode="json", exclude_none=True) for t in tracks]


def refresh_sessions(engine: Any, media_id: str) -> None:
    """Push updated tracks to every open session of a media item."""
    from app.media.identity import group

    ids = {media_id, *group(engine, media_id)}
    for session in [s for mid in sorted(ids) for s in engine.hub.sessions_for_media(mid)]:
        session.tracks = session_tracks(engine, media_id, session.help_lang)
        engine.hub.publish(
            {"type": "session.tracks", "payload": {"sessionId": session.id, "tracks": session.tracks}},
            session_id=session.id,
        )
