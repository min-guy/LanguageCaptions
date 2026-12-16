"""Media identity (§A6.3): link mirrors / offline copies of the same episode.

Linked media share tracks, cards and progress by resolving every member of a link group to one
canonical media id. 6D adds title normalization and audio fingerprints on top of this.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# SQL for a media row `m`'s video file: its own, else that of a downloaded copy linked to it (a download is its
# own row, an "offline_copy" resolving to the streamed original, which keeps the subtitles).
LOCAL_SQL = ("COALESCE(m.local_path, (SELECT o.local_path FROM media_alias a JOIN media o ON o.id=a.media_id "
             "WHERE a.url_pattern='link:canonical' AND a.title_norm=m.id AND o.local_path IS NOT NULL "
             "ORDER BY o.added_at DESC LIMIT 1))")


def local_file(engine: Any, media_id: str) -> Path | None:
    """The existing video file to cut audio/pictures from for `media_id` (see LOCAL_SQL)."""
    row = engine.db.query_one("SELECT " + LOCAL_SQL + " AS p FROM media m WHERE m.id=?", (media_id,))
    p = Path(row["p"]) if row and row["p"] else None
    return p if p is not None and p.is_file() else None


def _canon_row(engine: Any, media_id: str) -> str:
    row = engine.db.query_one(
        "SELECT title_norm FROM media_alias WHERE media_id=? AND url_pattern='link:canonical'",
        (media_id,),
    )
    return str(row["title_norm"]) if row and row["title_norm"] else media_id


def canonical(engine: Any, media_id: str) -> str:
    """The id a media item's identity group resolves to."""
    seen = {media_id}
    cur = media_id
    while True:
        nxt = _canon_row(engine, cur)
        if nxt in seen:
            return cur
        seen.add(nxt)
        cur = nxt


def link(engine: Any, media_id: str, other_id: str, relation: str = "mirror") -> str:
    """Make `media_id` resolve to the canonical id of `other_id`; returns that id."""
    target = canonical(engine, other_id)
    if canonical(engine, media_id) == target:
        return target
    engine.db.execute(
        "DELETE FROM media_alias WHERE media_id=? AND url_pattern='link:canonical'", (media_id,)
    )
    engine.db.execute(
        "INSERT INTO media_alias(media_id, url_pattern, title_norm) VALUES (?,?,?)",
        (media_id, "link:canonical", target),
    )
    engine.db.execute(
        "INSERT INTO media_alias(media_id, url_pattern, title_norm) VALUES (?,?,?)",
        (media_id, f"link:{relation}", other_id),
    )
    return target


def group(engine: Any, media_id: str) -> list[str]:
    """Every media id that resolves to the same canonical id."""
    root = canonical(engine, media_id)
    ids = {root, media_id}
    for row in engine.db.query(
        "SELECT media_id FROM media_alias WHERE url_pattern='link:canonical'"
    ):
        if canonical(engine, row["media_id"]) == root:
            ids.add(row["media_id"])
    return sorted(ids)


def mark(engine: Any, media_id: str, other_id: str, what: str) -> None:
    """Note that `media_id`'s link to `other_id` was checked (6D: "confirmed" by audio)."""
    if not engine.db.query_one(
        "SELECT 1 FROM media_alias WHERE media_id=? AND url_pattern=? AND title_norm=?",
        (media_id, f"link:{what}", other_id),
    ):
        engine.db.execute("INSERT INTO media_alias(media_id, url_pattern, title_norm) VALUES (?,?,?)",
                          (media_id, f"link:{what}", other_id))


def confirmed(engine: Any, media_id: str) -> bool:
    return engine.db.query_one(
        "SELECT 1 FROM media_alias WHERE media_id=? AND url_pattern='link:confirmed'", (media_id,)) is not None


def unlink(engine: Any, media_id: str, other_id: str) -> None:
    """Separate two items linked by mistake (6D: different audio); they are not linked again by title."""
    for x in (media_id, other_id):
        row = engine.db.query_one(
            "SELECT title_norm FROM media_alias WHERE media_id=? AND url_pattern='link:canonical'", (x,))
        other = other_id if x == media_id else media_id
        if row and row["title_norm"] in (canonical(engine, other), other):
            engine.db.execute(
                "DELETE FROM media_alias WHERE media_id=? AND url_pattern IN ('link:canonical','link:mirror','link:confirmed')",
                (x,))
    mark(engine, media_id, other_id, "not")
    mark(engine, other_id, media_id, "not")


def kept_apart(engine: Any, media_id: str, other_id: str) -> bool:
    """Audio showed these are different episodes."""
    return engine.db.query_one(
        "SELECT 1 FROM media_alias WHERE media_id=? AND url_pattern='link:not' AND title_norm IN (?,?)",
        (media_id, other_id, canonical(engine, other_id))) is not None
