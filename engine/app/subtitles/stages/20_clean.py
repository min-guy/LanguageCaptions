"""Stage 20 clean: styling leftovers, speaker tags, [music] lines, roll-up dedup."""

from __future__ import annotations

from app.contracts import SubtitleTrack
from app.subtitles.clean import clean_cues
from app.subtitles.stage import StageContext


class CleanStage:
    """Strip markup, speaker labels and sound-effect notes."""
    name = "clean"

    def run(self, track: SubtitleTrack, ctx: StageContext) -> SubtitleTrack:
        if not track.cues:
            return track
        word_text = ctx.data.setdefault("word_text", {})
        return track.model_copy(update={"cues": clean_cues(track.cues, word_text)})


STAGE = CleanStage()
