"""Stage 30 detect_language: lingua detection when the track language is 'und'."""

from __future__ import annotations

from app.contracts import SubtitleTrack
from app.subtitles.langdetect import SUPPORTED, detect_language
from app.subtitles.stage import StageContext


class DetectLanguageStage:
    """Detect the track language when it isn't known."""
    name = "detect_language"

    def run(self, track: SubtitleTrack, ctx: StageContext) -> SubtitleTrack:
        if track.lang != "und" or not track.cues:
            return track
        lang, conf = detect_language(track.cues)
        ctx.data["detected_lang"] = (lang, conf)
        if lang == "und":
            hint = (ctx.data.get("lang_hint") or "").split("-")[0].lower()
            lang = hint if hint in SUPPORTED else "und"
        return track.model_copy(update={"lang": lang})


STAGE = DetectLanguageStage()
