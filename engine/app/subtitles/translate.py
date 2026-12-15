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
# Subtitles in these languages rarely carry full stops, but a line ending in a sentence-final ending is a whole
# sentence (Korean 해요/했죠/한다/할까/하지/했어/좋네, Japanese です/ました/よ/ね/か/だ…). Connective endings
# (Korean 는데/면/고/서, Japanese て/けど/から) don't end one.
FINAL_ENDING = {
    "ko": re.compile(r"(요|죠|다|까|니|지|네|야|어|아|해|래|자|군|걸|게|냐|나요|라)[~\s]*$"),
    "ja": re.compile(r"(です|ます|でした|ました|ません|よ|ね|か|だ|た|の|わ|ぞ|さ|な|じゃん|ない|たい)[~〜ー\s]*$"),
}
# Version of the grouping a machine-translated track was made with (kept in its `origin`): reading a track
# back must group its cues the same way, or one cue's share of a sentence lands on the wrong lines.
GROUPING_V2 = "Machine translation (by sentence)"  # shown as the track label too
# Tracks translated line by line with context (app.ai.translators): every cue has its own translation, no grouping.
BY_LINE = "Machine translation (by line, with context)"


def merge_sentences(cues: list[Cue], *, max_gap_ms: int = 1500, max_cues: int = 4,
                    lang: str | None = None) -> list[list[int]]:
    """Group cue indices into sentence units (with `lang`, also by sentence-final endings: GROUPING_V2)."""
    final = FINAL_ENDING.get(lang or "")
    groups: list[list[int]] = []
    cur: list[int] = []
    for i, c in enumerate(cues):
        if cur:
            prev = cues[cur[-1]]
            ended = bool(SENT_END.search(prev.text.strip())) or bool(final and final.search(prev.text.strip()))
            if ended or c.startMs - prev.endMs > max_gap_ms or len(cur) >= max_cues:
                groups.append(cur)
                cur = []
        cur.append(i)
    if cur:
        groups.append(cur)
    return groups


def sentence_translations(cues: list[Cue], parts: list[str | None], tgt: str, *, src_lang: str | None = None,
                          origin: str | None = None) -> list[str | None]:
    """Machine translations are made per sentence and split over its cues (see translate_track), so one cue's
    share reads as a fragment ("I'll give" / "you a minute," / "Professor."). Give every cue of a sentence the
    whole sentence instead. `parts` is each cue's share, in `cues` order."""
    out = list(parts)
    if origin and origin.startswith(BY_LINE):
        return out
    for g in merge_sentences(cues, lang=src_lang if origin == GROUPING_V2 else None):
        whole = join_texts([p for i in g if (p := parts[i])], tgt)
        for i in g:
            out[i] = whole or parts[i]
    return out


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
    groups = merge_sentences(cues, lang=str(track.lang))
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
    from app.subtitles.sessions import group_tracks, help_lang_for, refresh_sessions, target_langs
    from app.subtitles.store import order_tracks, save_track

    tgt = tgt or help_lang_for(engine)
    tracks = group_tracks(engine, media_id)  # a download uses the subtitles of the page it came from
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

    from app.ai import translators

    if translators.choose(engine) is not None:
        cues = list(src.cues or [])

        def on_window(start: int, res: list[str]) -> None:
            on_batch([c.model_copy(update={"translation": t}) for c, t in zip(cues[start:start + len(res)], res,
                                                                              strict=True)])

        texts, info = translators.translate_lines(engine, [c.text for c in cues], str(src.lang), tgt,
                                                  title=_media_title(engine, media_id), on_window=on_window)
        origin = f"{BY_LINE} · {'Gemini' if info['provider'] == 'gemini' else 'local model'}"
        mt = SubtitleTrack(
            id=f"{src.id}-mt-{tgt}", lang=tgt, kind="mt", label=origin,  # type: ignore[arg-type]
            cues=[Cue(id=f"{c.id}-mt", startMs=c.startMs, endMs=c.endMs, text=t) for c, t in zip(cues, texts, strict=True)])
        save_track(engine.db, media_id, mt, origin=origin)
        refresh_sessions(engine, media_id)
        res: dict[str, Any] = {"trackId": mt.id, "cues": len(cues), "src": src.lang, "tgt": tgt, **info}
        return res
    mt = translate_track(src, tgt, runtime.translate, on_batch=on_batch)
    save_track(engine.db, media_id, mt, origin=GROUPING_V2)
    refresh_sessions(engine, media_id)
    return {"trackId": mt.id, "cues": len(mt.cues or []), "src": src.lang, "tgt": tgt}


def _media_title(engine: Any, media_id: str) -> str | None:
    """Title of the show/episode, given to the translator as background."""
    try:
        row = engine.db.query_one("SELECT title, episode FROM media WHERE id=?", (media_id,))
    except Exception:  # noqa: BLE001
        return None
    if not row or not row["title"]:
        return None
    return " · ".join(str(x) for x in (row["title"], row["episode"]) if x)
