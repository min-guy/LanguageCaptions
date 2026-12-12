"""Stage 40 tokenize: language-pack tokens (EchoLanguagePack fallback) + word-timing remap."""

from __future__ import annotations

from app.contracts import Cue, SubtitleTrack, Token, WordTiming
from app.subtitles.stage import StageContext


def remap_words(cue: Cue, tokens: list[Token], texts: list[str]) -> list[WordTiming] | None:
    """Locate each timed word in cue.text, then map it to the token covering that offset."""
    if not cue.words or len(texts) != len(cue.words):
        return None
    cursor = 0
    out: dict[int, WordTiming] = {}
    for w, t in zip(cue.words, texts, strict=True):
        pos = cue.text.find(t, cursor)
        if pos < 0:
            continue
        cursor = pos + len(t)
        idx = next((k for k, tok in enumerate(tokens) if tok.isWord and tok.end > pos), None)
        if idx is None or tokens[idx].start >= cursor:
            continue
        if idx in out:
            out[idx] = WordTiming(startMs=out[idx].startMs, endMs=w.endMs, i=idx)
        else:
            out[idx] = WordTiming(startMs=w.startMs, endMs=w.endMs, i=idx)
    return [out[k] for k in sorted(out)] or None


class TokenizeStage:
    """Split cue text into tokens with lemmas."""
    name = "tokenize"

    def run(self, track: SubtitleTrack, ctx: StageContext) -> SubtitleTrack:
        if not track.cues:
            return track
        from app.dictionary.resolve import tokenize_text

        engine = ctx.data.get("engine")
        overrides = ctx.data.get("overrides")
        if overrides is None and engine is not None:  # user's token merge/split overrides (3C)
            from app.learning.vocab import list_overrides

            overrides = list_overrides(engine.db, track.lang)
        word_text: dict[str, list[str]] = ctx.data.get("word_text", {})
        cues: list[Cue] = []
        for cue in track.cues:
            if cue.tokens is not None:
                cues.append(cue)
                continue
            tokens = tokenize_text(track.lang, cue.text, overrides)  # + group()
            words = remap_words(cue, tokens, word_text[cue.id]) if cue.id in word_text else None
            cues.append(cue.model_copy(update={"tokens": tokens, "words": words}))
        return track.model_copy(update={"cues": cues})


STAGE = TokenizeStage()
