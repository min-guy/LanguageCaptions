"""Pre-translation of a subtitle track (4B, §A12.4 M6).

Cues are merged into sentences (punctuation + pause gaps) before MT, then each translation is
split back over its cues by length ratio. Results are stored as a `mt` track in the help language;
`session.cueUpdate` events deliver lines to open panels as batches finish.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from app.contracts import Cue, SubtitleTrack

SENT_END = re.compile(r"[.!?。！？…」』）)\"]\s*$")
NO_SPACE_LANGS = {"ja", "zh"}


def merge_sentences(cues: list[Cue], *, max_gap_ms: int = 1500, max_cues: int = 4) -> list[list[int]]:
    """Group cue indices into sentence units."""
    groups: list[list[int]] = []
    cur: list[int] = []
    for i, c in enumerate(cues):
        if cur:
            prev = cues[cur[-1]]
            ended = bool(SENT_END.search(prev.text.strip()))
            if ended or c.startMs - prev.endMs > max_gap_ms or len(cur) >= max_cues:
                groups.append(cur)
                cur = []
        cur.append(i)
    if cur:
        groups.append(cur)
    return groups


def join_texts(texts: list[str], lang: str) -> str:
    """Join texts with the language's separator (no spaces for ja/zh)."""
    sep = "" if lang in NO_SPACE_LANGS else " "
    return sep.join(t.strip().replace("\n", sep) for t in texts if t.strip())


def split_translation(text: str, weights: list[int], tgt: str) -> list[str]:
    """Split `text` into len(weights) parts proportional to the source cue lengths."""
    n = len(weights)
    if n == 1:
        return [text]
    units = list(text) if tgt in NO_SPACE_LANGS else text.split(" ")
    sep = "" if tgt in NO_SPACE_LANGS else " "
    total = max(1, sum(weights))
    out: list[str] = []
    pos = 0
    acc = 0
    for k, w in enumerate(weights):
        acc += w
        end = len(units) if k == n - 1 else round(len(units) * acc / total)
        end = max(end, pos + (1 if pos < len(units) else 0))
        out.append(sep.join(units[pos:end]).strip())
        pos = end
    return out


def translate_track(
    track: SubtitleTrack, tgt: str, translate: Callable[[list[str], str, str], list[str]],
    *, batch: int = 32, on_batch: Callable[[list[Cue]], None] | None = None,
) -> SubtitleTrack:
    """Return a new `mt` track (lang `tgt`) aligned 1:1 with `track`'s cues."""
    cues = list(track.cues or [])
    groups = merge_sentences(cues)
    out: list[Cue | None] = [None] * len(cues)
    for b in range(0, len(groups), batch):
        chunk = groups[b:b + batch]
        sources = [join_texts([cues[i].text for i in g], str(track.lang)) for g in chunk]
        results = translate(sources, str(track.lang), tgt)
        done: list[Cue] = []
        for g, res in zip(chunk, results, strict=True):
            parts = split_translation(res, [max(1, len(cues[i].text)) for i in g], tgt)
            for i, part in zip(g, parts, strict=True):
                c = cues[i]
                out[i] = Cue(id=f"{c.id}-mt", startMs=c.startMs, endMs=c.endMs, text=part or res)
                done.append(c.model_copy(update={"translation": part or res}))
        if on_batch:
            on_batch(done)
    return SubtitleTrack(
        id=f"{track.id}-mt-{tgt}", lang=tgt, kind="mt", label=f"Machine translation ({tgt})",  # type: ignore[arg-type]
        cues=[c for c in out if c is not None],
    )


def translate_media(engine: Any, media_id: str, tgt: str | None = None, *,
                    progress: Callable[[float, str], object] | None = None, force: bool = False) -> dict[str, Any]:
    """Translate the media's main target-language track into the help language and store it."""
    from app.ai import runtime
    from app.subtitles.sessions import help_lang_for, refresh_sessions, target_langs
    from app.subtitles.store import load_tracks, order_tracks, save_track

    tgt = tgt or help_lang_for(engine)
    tracks = load_tracks(engine.db, media_id)
    if not force and any(t.lang == tgt and t.kind != "mt" and t.cues for t in tracks):
        return {"skipped": "a human translation track exists"}
    src_tracks = [t for t in order_tracks(tracks, target_langs(engine), tgt)
                  if t.lang not in (tgt, "und") and t.kind != "mt" and t.cues]
    if not src_tracks:
        return {"skipped": "no target-language track"}
    src = src_tracks[0]
    if not force and any(t.id == f"{src.id}-mt-{tgt}" for t in tracks):
        return {"skipped": "already translated"}
    total = max(1, len(src.cues or []))
    done = 0

    def on_batch(cues: list[Cue]) -> None:
        nonlocal done
        done += len(cues)
        if progress:
            progress(min(0.95, done / total), f"Translated {done}/{total} lines")
        for s in engine.hub.sessions_for_media(media_id):
            engine.hub.publish({"type": "session.cueUpdate", "payload": {
                "sessionId": s.id, "trackId": src.id,
                "cues": [c.model_dump(mode="json", exclude_none=True) for c in cues]}}, session_id=s.id)

    mt = translate_track(src, tgt, runtime.translate, on_batch=on_batch)
    save_track(engine.db, media_id, mt, origin="mt")
    refresh_sessions(engine, media_id)
    return {"trackId": mt.id, "cues": len(mt.cues or []), "src": src.lang, "tgt": tgt}
