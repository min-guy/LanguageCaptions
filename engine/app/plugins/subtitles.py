"""Wire the subtitle pipeline into sessions: uploads become `process_track` jobs, and new
sessions start with every stored track of their media."""

from __future__ import annotations

from typing import Any


def setup(ctx: Any) -> None:
    from app.subtitles.sessions import session_tracks

    def on_upload(engine: Any, session: Any, body: Any, track_id: str) -> str | None:
        job = engine.jobs.enqueue(
            "process_track",
            {
                "mediaId": session.media.mediaId,
                "trackId": track_id,
                "upload": body.model_dump(mode="json", exclude_none=True),
                "helpLang": session.help_lang,
            },
            media_id=session.media.mediaId,
        )
        return str(job.id)

    def on_created(session: Any) -> None:
        media = session.media
        if media.source in ("site", "generic") and media.title:
            from app.subtitles.identity import auto_link

            try:
                auto_link(ctx, media.mediaId, media.title)
            except Exception as e:  # noqa: BLE001  (identity is best-effort)
                import logging

                logging.getLogger(__name__).warning("episode identity failed: %s", e)
        session.tracks = session_tracks(ctx, session.media.mediaId, session.help_lang)

    def on_start() -> None:
        from app.subtitles.dedupe import remove_duplicates

        try:
            remove_duplicates(ctx.db)
        except Exception:
            import logging

            logging.getLogger(__name__).warning("duplicate subtitle cleanup failed", exc_info=True)

    ctx.extras.setdefault("on_start", []).append(on_start)
    ctx.hub.track_processors.append(on_upload)
    ctx.hub.on_session_created.append(on_created)
