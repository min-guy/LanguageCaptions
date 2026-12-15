"""Duplicate subtitle tracks: the same subtitles uploaded again (a page visited again, the same caption track in
another format) are not stored twice. Two tracks of one video are the same when they have the same language, kind
and text (whitespace and line breaks ignored, so a re-split copy counts too). Tracks in different languages, and
human vs machine tracks, are always kept apart."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

log = logging.getLogger(__name__)


def fingerprint(texts: list[str]) -> str:
    """Hash of the text's distinct lines in order (whitespace ignored). Rolling captions, where each cue repeats
    the previous line, and copies split into other cues give the same hash when the lines are the same."""
    seen: dict[str, None] = {}
    for t in texts:
        for line in t.splitlines():
            key = "".join(line.split())
            if key:
                seen.setdefault(key, None)
    return hashlib.sha1("\n".join(seen).encode("utf-8")).hexdigest()


def _stored(db: Any, track_id: str) -> str:
    return fingerprint([str(r["text"]) for r in db.query(
        "SELECT text FROM subtitle_line WHERE track_id=? ORDER BY idx", (track_id,))])


def same_as(db: Any, media_id: str, track_id: str, lang: str, kind: str, texts: list[str]) -> str | None:
    """Id of a stored track of the media with the same language, kind and text (not `track_id` itself)."""
    if not texts:
        return None
    fp = fingerprint(texts)
    for r in db.query("SELECT id FROM subtitle_track WHERE media_id=? AND lang=? AND kind=? AND id!=? "
                      "ORDER BY created_at", (media_id, lang, kind, track_id)):
        if _stored(db, str(r["id"])) == fp:
            return str(r["id"])
    return None


def drop(db: Any, track_id: str) -> None:
    """Remove a track, its lines and the machine translations made from it."""
    with db.transaction() as conn:
        for tid in [track_id, *(str(r["id"]) for r in conn.execute(
                "SELECT id FROM subtitle_track WHERE id LIKE ?", (f"{track_id}-mt-%",)).fetchall())]:
            conn.execute("DELETE FROM subtitle_line WHERE track_id=?", (tid,))
            conn.execute("DELETE FROM subtitle_track WHERE id=?", (tid,))


def remove_duplicates(db: Any) -> int:
    """Remove stored duplicates (run at engine start). Of each set of copies, the one with a machine translation
    made from it is kept, else the oldest. Returns how many tracks were removed."""
    removed = 0
    groups = db.query("SELECT media_id, lang, kind FROM subtitle_track WHERE id NOT LIKE '%-mt-%' "
                      "GROUP BY media_id, lang, kind HAVING COUNT(*) > 1")
    for g in groups:
        rows = db.query("SELECT id FROM subtitle_track WHERE media_id=? AND lang=? AND kind=? "
                        "AND id NOT LIKE '%-mt-%' ORDER BY created_at", (g["media_id"], g["lang"], g["kind"]))
        by_fp: dict[str, list[str]] = {}
        for r in rows:
            by_fp.setdefault(_stored(db, str(r["id"])), []).append(str(r["id"]))
        for ids in by_fp.values():
            if len(ids) < 2:
                continue
            keep = next((i for i in ids if db.query_one(
                "SELECT 1 FROM subtitle_track WHERE id LIKE ?", (f"{i}-mt-%",))), ids[0])
            for i in ids:
                if i != keep:
                    drop(db, i)
                    removed += 1
    if removed:
        log.info("removed %d duplicate subtitle tracks", removed)
    return removed
