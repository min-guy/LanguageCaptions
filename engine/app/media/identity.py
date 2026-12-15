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
