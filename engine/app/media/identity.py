"""Media identity (§A6.3): link mirrors / offline copies of the same episode.

Linked media share tracks, cards and progress by resolving every member of a link group to one
canonical media id. 6D adds title normalization and audio fingerprints on top of this.
"""

from __future__ import annotations

from typing import Any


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
