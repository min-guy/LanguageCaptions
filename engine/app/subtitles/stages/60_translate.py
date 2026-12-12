"""Stage 60 translate (4B): mark tracks that need machine translation.

The stage does not translate inline (MT can take minutes): it records the need in
``ctx.data["needs_translation"]``; `app.subtitles.sessions.ingest_and_store` then queues a
`translate` job once the track is saved (human tracks in the help language are preferred and
aligned by time instead).
"""

from __future__ import annotations

from app.contracts import SubtitleTrack
from app.subtitles.stage import StageContext


class TranslateStage:
    """Flag tracks that need a machine translation into the help language."""
    name = "translate"

    def run(self, track: SubtitleTrack, ctx: StageContext) -> SubtitleTrack:
        help_lang = ctx.help_lang or "en"
        lang = str(track.lang)
        if track.cues and lang not in (help_lang, "und") and track.kind != "mt":
            ctx.data["needs_translation"] = help_lang
        return track


STAGE = TranslateStage()
