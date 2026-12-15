"""Persist processed subtitle tracks (subtitle_track / subtitle_line) and load them back.

Also decides which tracks are *target* (study) tracks and which one is the *translation* track,
and aligns the translation onto the target cues (A7: "human track aligned by time overlap").
"""

from __future__ import annotations

import json
from typing import Any

from app.contracts import Cue, SubtitleTrack, Token
from app.subtitles.align import align_translation

KIND_PRIORITY = {"human": 0, "user_file": 1, "auto": 2, "whisper": 3, "ocr": 4, "mt": 5}


def save_track(db: Any, media_id: str, track: SubtitleTrack, origin: str | None = None) -> None:
    """Insert or replace a processed track and all its lines."""
    rows = [
        (
            track.id, i, c.startMs, c.endMs, c.text,
            json.dumps(
                {
                    "tokens": [t.model_dump(mode="json", exclude_none=True) for t in c.tokens or []],
                    "words": [w.model_dump(mode="json") for w in c.words or []] or None,
                    "id": c.id,
                },
                ensure_ascii=False,
            ),
            c.translation,
        )
        for i, c in enumerate(track.cues or [])
    ]
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO subtitle_track(id, media_id, lang, kind, origin) VALUES (?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET lang=excluded.lang, kind=excluded.kind, "
            "origin=COALESCE(excluded.origin, origin)",
            (track.id, media_id, track.lang, track.kind, origin or track.label),
        )
        conn.execute("DELETE FROM subtitle_line WHERE track_id=?", (track.id,))
        conn.executemany(
            "INSERT INTO subtitle_line(track_id, idx, start_ms, end_ms, text, tokens_json, "
            "translation) VALUES (?,?,?,?,?,?,?)",
            rows,
        )


def _cue(row: Any, track_id: str) -> Cue:
    data = json.loads(row["tokens_json"]) if row["tokens_json"] else {}
    if isinstance(data, list):  # tolerate a bare token list
        data = {"tokens": data}
    return Cue(
        id=data.get("id") or f"{track_id}-{row['idx']}",
        startMs=row["start_ms"],
        endMs=row["end_ms"],
        text=row["text"],
        tokens=[Token(**t) for t in data.get("tokens") or []] or None,
        translation=row["translation"],
        words=data.get("words") or None,
    )


def load_tracks(db: Any, media_id: str) -> list[SubtitleTrack]:
    """All stored tracks of a media item."""
    tracks = db.query(
        "SELECT id, lang, kind, origin FROM subtitle_track WHERE media_id=? ORDER BY created_at, id",
        (media_id,),
    )
    out: list[SubtitleTrack] = []
    for t in tracks:
        lines = db.query(
            "SELECT idx, start_ms, end_ms, text, tokens_json, translation FROM subtitle_line "
            "WHERE track_id=? ORDER BY idx",
            (t["id"],),
        )
        if not lines:
            continue
        out.append(
            SubtitleTrack(
                id=t["id"], lang=t["lang"], kind=t["kind"], label=t["origin"],
                cues=[_cue(r, t["id"]) for r in lines],
            )
        )
    return out


def pick_translation(tracks: list[SubtitleTrack], help_lang: str) -> SubtitleTrack | None:
    """Best translation track for the help language."""
    cands = [t for t in tracks if t.lang == help_lang and t.cues]
    return min(cands, key=lambda t: KIND_PRIORITY.get(t.kind, 9)) if cands else None


def with_translations(tracks: list[SubtitleTrack], help_lang: str) -> list[SubtitleTrack]:
    """Return tracks with the help-language track aligned onto every other-language track.

    Cues that already carry a translation (e.g. from MT) keep it.
    """
    tr = pick_translation(tracks, help_lang)
    if tr is None:
        return tracks
    out: list[SubtitleTrack] = []
    for t in tracks:
        if t.lang == help_lang or not t.cues:
            out.append(t)
            continue
        aligned = align_translation(t.cues, tr.cues or [])
        if tr.kind == "mt":  # split sentence translations: show the whole sentence on each of its cues
            from app.subtitles.translate import sentence_translations

            whole = sentence_translations(t.cues, [a.translation for a in aligned], tr.lang, src_lang=t.lang,
                                          origin=tr.label)
            aligned = [a.model_copy(update={"translation": w}) for a, w in zip(aligned, whole, strict=True)]
        merged = [
            a if not orig.translation else a.model_copy(update={"translation": orig.translation})
            for orig, a in zip(t.cues, aligned, strict=False)
        ]
        out.append(t.model_copy(update={"cues": merged}))
    return out


def order_tracks(tracks: list[SubtitleTrack], target_langs: list[str], help_lang: str) -> list[SubtitleTrack]:
    """Target-language tracks first (best kind first), the help-language track last."""

    def key(t: SubtitleTrack) -> tuple[int, int, int]:
        lang_rank = target_langs.index(t.lang) if t.lang in target_langs else (99 if t.lang == help_lang else 50)
        return (lang_rank, KIND_PRIORITY.get(t.kind, 9), -(len(t.cues or [])))

    return sorted(tracks, key=key)
