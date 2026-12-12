"""Stage 50 annotate: group multi-token units, attach `lemmaId` + vocabulary `state` to word tokens.

With `ctx.data["engine"]` (an EngineContext) lexemes are upserted and states read from
`user_word`. `ctx.data["record_seen"] = True` (set by the process-media job, once per processed
track) also counts sightings and applies the implicit probably-known rule. `ctx.data["overrides"]`
may carry preloaded token overrides; otherwise they are read from the DB. Without an engine the
stage only does grouping.
"""

from __future__ import annotations

from collections import Counter

from app.contracts import Cue, SubtitleTrack, Token
from app.langpacks.base import LanguagePack
from app.subtitles.stage import StageContext


class AnnotateStage:
    """Attach word ids and known/unknown state to tokens."""
    name = "annotate"

    def run(self, track: SubtitleTrack, ctx: StageContext) -> SubtitleTrack:
        if not track.cues:
            return track
        engine = ctx.data.get("engine")
        if engine is None:
            return track
        from app.dictionary.resolve import pack_for
        from app.learning import vocab

        pack: LanguagePack = pack_for(track.lang)
        cache: dict[tuple[str, str, str], int] = {}
        sightings: Counter[int] = Counter()
        cues: list[Cue] = []
        for cue in track.cues:
            if not cue.tokens:
                cues.append(cue)
                continue
            tokens = [t.model_copy() for t in cue.tokens]
            ids: dict[int, int] = {}
            for i, t in enumerate(tokens):
                if not t.isWord or not t.lemma:
                    continue
                key = vocab.token_key(t, pack.reading(t))
                if key not in cache:
                    cache[key] = vocab.upsert_lexeme(engine.db, track.lang, *key)
                ids[i] = cache[key]
                sightings[cache[key]] += 1
            states = vocab.get_states(engine.db, ids.values())
            for i, lid in ids.items():
                tokens[i] = tokens[i].model_copy(
                    update={"lemmaId": lid, "state": states.get(lid, "unknown")}
                )
            cues.append(cue.model_copy(update={"tokens": tokens}))
        if ctx.data.get("record_seen"):
            promoted = vocab.record_sightings(engine, dict(sightings))
            if promoted:  # implicit known: reflect in this track's tokens
                cues = [_refresh(c, promoted) for c in cues]
        return track.model_copy(update={"cues": cues})


def _refresh(cue: Cue, promoted: dict[int, str]) -> Cue:
    if not cue.tokens:
        return cue
    toks: list[Token] = [
        t.model_copy(update={"state": promoted[t.lemmaId]}) if t.lemmaId in promoted else t
        for t in cue.tokens
    ]
    return cue.model_copy(update={"tokens": toks})


STAGE = AnnotateStage()
