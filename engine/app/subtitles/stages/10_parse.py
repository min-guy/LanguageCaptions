"""Stage 10 parse: raw upload (ctx.data["raw"] = {format, body}) -> Cue[]."""

from __future__ import annotations

from app.contracts import SubtitleTrack
from app.subtitles.parsers import parse_subtitles
from app.subtitles.stage import StageContext


class ParseStage:
    """Parse the raw file into cues."""
    name = "parse"

    def run(self, track: SubtitleTrack, ctx: StageContext) -> SubtitleTrack:
        raw = ctx.data.get("raw")
        if not raw:
            return track
        res = parse_subtitles(raw["body"], raw.get("format"))
        ctx.data["word_text"] = res.word_text
        ctx.data["lang_hint"] = res.lang_hint
        ctx.data["parsed_format"] = res.format
        return track.model_copy(update={"cues": res.cues})


STAGE = ParseStage()
