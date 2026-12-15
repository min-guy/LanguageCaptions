"""Vocabulary model (A8): word states, promotion rules, `vocab.changed` events, token overrides.

States: unknown / learning / known / ignored, stored in `user_word` keyed by `lexeme.id` (the
`lemmaId` everywhere in the API). Promotion rules:

* mining a card          -> `learning` (only from unknown)         `promote_mined`
* FSRS stability > 21 d  -> `known`  (from unknown/learning)       `promote_by_stability` (srs calls)
* manual change          -> any state                              `set_state`
* "mark line known"      -> `known` for unknown words of a line    `mark_line_known`
* implicit "probably known": an unknown word never looked up that was seen
  `implicit_known_after` times (settings.user.implicitKnownSightings, default 10; 0 = off)
                                                                   `record_sightings`
Every change publishes one `vocab.changed` event through the hub.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from app.contracts import Token, VocabItem, VocabQuery, VocabResponse

if TYPE_CHECKING:
    from app.api.common import EngineContext
    from app.store.db import Database

STATES = ("unknown", "learning", "known", "ignored")
KNOWN_STABILITY_DAYS = 21.0
DEFAULT_IMPLICIT_KNOWN_AFTER = 10
_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"


# -- lexemes ----------------------------------------------------------------------------
def token_key(tok: Token, reading: str | None = None) -> tuple[str, str, str]:
    """Identity of a word: (lemma, reading, pos)."""
    return (tok.lemma, tok.reading or reading or "", tok.pos or "")


def upsert_lexeme(db: Database, lang: str, lemma: str, reading: str = "", pos: str = "") -> int:
    """Id of a lexeme, inserting it if new."""
    row = db.query_one(
        "SELECT id FROM lexeme WHERE lang=? AND lemma=? AND reading=? AND pos=?",
        (lang, lemma, reading, pos),
    )
    if row:
        return int(row["id"])
    db.execute(
        "INSERT OR IGNORE INTO lexeme(lang, lemma, reading, pos) VALUES (?,?,?,?)",
        (lang, lemma, reading, pos),
    )
    row = db.query_one(
        "SELECT id FROM lexeme WHERE lang=? AND lemma=? AND reading=? AND pos=?",
        (lang, lemma, reading, pos),
    )
    assert row is not None
    return int(row["id"])


def get_states(db: Database, lemma_ids: Iterable[int]) -> dict[int, str]:
    """Known/learning/unknown/ignored state of many lexemes."""
    ids = list(dict.fromkeys(lemma_ids))
    out: dict[int, str] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        for r in db.query(
            f"SELECT lexeme_id, state FROM user_word WHERE lexeme_id IN ({','.join('?' * len(chunk))})",
            tuple(chunk),
        ):
            out[int(r["lexeme_id"])] = r["state"]
    return out


def get_state(db: Database, lemma_id: int) -> str:
    """State of one lexeme ("unknown" if never set)."""
    return get_states(db, [lemma_id]).get(lemma_id, "unknown")


def lexeme_exists(db: Database, lemma_id: int) -> bool:
    """Whether a lexeme id exists."""
    return db.query_one("SELECT 1 FROM lexeme WHERE id=?", (lemma_id,)) is not None


# -- state changes ------------------------------------------------------------------------
def _publish(ctx: EngineContext, changes: dict[int, str]) -> None:
    if changes:
        ctx.hub.publish(
            {"type": "vocab.changed",
             "payload": {"lemmaIds": list(changes), "states": {str(k): v for k, v in changes.items()}}}
        )


def set_states(
    ctx: EngineContext, changes: dict[int, str], *, only_from: tuple[str, ...] | None = None
) -> dict[int, str]:
    """Apply many state changes atomically; publishes one `vocab.changed`. Returns the ids that
    actually changed. With `only_from`, words in other states are left alone."""
    for st in changes.values():
        if st not in STATES:
            raise ValueError(f"bad state {st!r}")
    current = get_states(ctx.db, changes)
    applied: dict[int, str] = {}
    with ctx.db.transaction() as conn:
        for lid, st in changes.items():
            cur = current.get(lid, "unknown")
            if cur == st or (only_from is not None and cur not in only_from):
                continue
            conn.execute(
                "INSERT INTO user_word(lexeme_id, state, first_seen_at) VALUES (?,?," + _NOW + ") "
                f"ON CONFLICT(lexeme_id) DO UPDATE SET state=excluded.state, updated_at={_NOW}",
                (lid, st),
            )
            applied[lid] = st
    _publish(ctx, applied)
    return applied


def set_state(
    ctx: EngineContext, lemma_id: int, state: str, *, only_from: tuple[str, ...] | None = None
) -> bool:
    """Change a word's state; only_from limits which current states may change."""
    return bool(set_states(ctx, {lemma_id: state}, only_from=only_from))


set_word_state = set_state  # name used by app.learning.cards


def promote_mined(ctx: EngineContext, lemma_id: int) -> bool:
    """Mining moves a word to learning (never demotes known/ignored)."""
    return set_state(ctx, lemma_id, "learning", only_from=("unknown",))


def promote_by_stability(ctx: EngineContext, lemma_id: int, stability_days: float | None) -> bool:
    """FSRS rule: stability above 21 days makes the word known. Called by srs after a review."""
    if stability_days is None or stability_days <= KNOWN_STABILITY_DAYS:
        return False
    return set_state(ctx, lemma_id, "known", only_from=("unknown", "learning"))


def mark_line_known(ctx: EngineContext, lang: str, tokens: list[Token]) -> dict[int, str]:
    """"Mark line known": unknown word tokens of a line become known (learning/ignored stay)."""
    ids = [
        upsert_lexeme(ctx.db, lang, *token_key(t)) for t in tokens if t.isWord and t.lemma
    ]
    return set_states(ctx, dict.fromkeys(ids, "known"), only_from=("unknown",))


def implicit_known_after(ctx: EngineContext) -> int:
    """Seen-count after which an untouched word counts as known (0 = off)."""
    user = ctx.prefs.get("user", {}) or {}
    try:
        return int(user.get("implicitKnownSightings", DEFAULT_IMPLICIT_KNOWN_AFTER))
    except (TypeError, ValueError):
        return DEFAULT_IMPLICIT_KNOWN_AFTER


def record_sightings(ctx: EngineContext, counts: dict[int, int]) -> dict[int, str]:
    """Add sightings (lemma id -> occurrences); applies the implicit probably-known rule."""
    if not counts:
        return {}
    with ctx.db.transaction() as conn:
        for lid, n in counts.items():
            conn.execute(
                "INSERT INTO user_word(lexeme_id, seen_count, first_seen_at) VALUES (?,?," + _NOW + ") "
                "ON CONFLICT(lexeme_id) DO UPDATE SET seen_count=seen_count+excluded.seen_count",
                (lid, n),
            )
    n_after = implicit_known_after(ctx)
    if n_after <= 0:
        return {}
    ids = list(counts)
    promote: dict[int, str] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        for r in ctx.db.query(
            "SELECT lexeme_id FROM user_word WHERE state='unknown' AND lookup_count=0 AND "
            f"seen_count>=? AND lexeme_id IN ({','.join('?' * len(chunk))})",
            (n_after, *chunk),
        ):
            promote[int(r["lexeme_id"])] = "known"
    return set_states(ctx, promote, only_from=("unknown",))


def record_lookup(ctx: EngineContext, lemma_id: int) -> None:
    """Note a dictionary lookup (word history + daily stats)."""
    ctx.db.execute(
        "INSERT INTO user_word(lexeme_id, lookup_count, first_seen_at) VALUES (?,1," + _NOW + ") "
        "ON CONFLICT(lexeme_id) DO UPDATE SET lookup_count=lookup_count+1",
        (lemma_id,),
    )
    from app.learning.activity import bump

    bump(ctx.db, "lookups")


def seen_count(db: Database, lemma_id: int) -> int:
    """How often a word has appeared in watched lines."""
    row = db.query_one("SELECT seen_count FROM user_word WHERE lexeme_id=?", (lemma_id,))
    return int(row["seen_count"]) if row else 0


# -- listing --------------------------------------------------------------------------------
_SORTS = {
    "seen": "u.seen_count DESC, l.lemma",
    "recent": "u.updated_at DESC, l.lemma",
    "alpha": "l.lemma COLLATE NOCASE, l.id",
    "freq": "f.rank IS NULL, f.rank, u.seen_count DESC, l.lemma",  # dict.db frequency list (lexeme_freq)
}


def list_vocab(db: Database, q: VocabQuery) -> VocabResponse:
    """Paged, filtered vocabulary list."""
    where, args = ["1=1"], []  # type: list[str], list[Any]
    if q.lang:
        where.append("l.lang=?")
        args.append(q.lang)
    if q.state:
        where.append("u.state=?")
        args.append(q.state)
    if q.q:
        like = "%" + q.q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(l.lemma LIKE ? ESCAPE '\\' OR l.reading LIKE ? ESCAPE '\\')")
        args += [like, like]
    cond = " AND ".join(where)
    frm = "FROM user_word u JOIN lexeme l ON l.id=u.lexeme_id LEFT JOIN lexeme_freq f ON f.lexeme_id=l.id"
    total = db.query_one(f"SELECT COUNT(*) AS n {frm} WHERE {cond}", tuple(args))
    limit = min(q.limit or 100, 100_000)
    rows = db.query(
        f"SELECT l.id, l.lang, l.lemma, l.reading, l.pos, u.state, u.seen_count, u.lookup_count, "
        f"u.first_seen_at, u.updated_at, f.rank {frm} WHERE {cond} ORDER BY {_SORTS[q.sort or 'seen']} "
        "LIMIT ? OFFSET ?",
        (*args, limit, q.offset or 0),
    )
    items = [
        VocabItem(
            lemmaId=r["id"], lang=r["lang"], lemma=r["lemma"], reading=r["reading"] or None,
            pos=r["pos"] or None, state=r["state"], seenCount=r["seen_count"],
            lookupCount=r["lookup_count"], firstSeenAt=r["first_seen_at"], updatedAt=r["updated_at"],
            freqRank=r["rank"],
        )
        for r in rows
    ]
    return VocabResponse(items=items, total=int(total["n"]) if total else 0)


# -- token overrides (merge / split) ----------------------------------------------------------
def add_override(db: Database, lang: str, text: str, pieces: list[str]) -> int:
    """Persist an override: wherever `text` spans whole tokens it is re-tokenized as `pieces`
    (one piece = merge, several = split). Replaces an existing override for the same text."""
    pieces = [p for p in pieces if p.strip()]
    if not pieces:
        raise ValueError("pieces must not be empty")
    if "".join(pieces).replace(" ", "") != text.replace(" ", ""):
        raise ValueError("pieces must spell out the text")
    with db.transaction() as conn:
        conn.execute("DELETE FROM token_override WHERE lang=? AND text=?", (lang, text))
        cur = conn.execute(
            "INSERT INTO token_override(lang, text, split_json) VALUES (?,?,?)",
            (lang, text, json.dumps(pieces, ensure_ascii=False)),
        )
        return int(cur.lastrowid or 0)


def delete_override(db: Database, override_id: int) -> bool:
    """Delete a user dictionary override."""
    return db.execute("DELETE FROM token_override WHERE id=?", (override_id,)) > 0


def list_overrides(db: Database, lang: str | None = None) -> list[dict[str, Any]]:
    """User dictionary overrides, optionally for one language."""
    rows = db.query(
        "SELECT id, lang, text, split_json FROM token_override"
        + (" WHERE lang=?" if lang else "") + " ORDER BY id",
        (lang,) if lang else (),
    )
    return [{"id": r["id"], "lang": r["lang"], "text": r["text"], "pieces": json.loads(r["split_json"])}
            for r in rows]


def apply_overrides(
    tokens: list[Token], text: str, overrides: list[dict[str, Any]]
) -> list[Token]:
    """Re-tokenize spans of `tokens` (offsets into `text`) as the override pieces."""
    for ov in sorted(overrides, key=lambda o: -len(o["text"])):
        tokens = _apply_one(tokens, text, ov["text"], ov["pieces"])
    return tokens


def _apply_one(tokens: list[Token], text: str, target: str, pieces: list[str]) -> list[Token]:
    out: list[Token] = []
    i = 0
    while i < len(tokens):
        first = tokens[i]
        j = next(
            (k for k in range(i, len(tokens)) if text[first.start : tokens[k].end] == target), None
        )
        if j is None or not first.isWord and not tokens[j].isWord:
            out.append(first)
            i += 1
            continue
        if j == i and len(pieces) == 1 and pieces[0] == first.surface:
            out.append(first)  # already the wanted shape
            i += 1
            continue
        pos, base = first.start, first
        for piece in pieces:
            s = text.find(piece, pos, tokens[j].end)
            if s < 0:
                s = pos
            e = s + len(piece)
            word = any(c.isalnum() for c in piece)
            out.append(Token(
                surface=piece, lemma=piece, pos=base.pos if word else "punct", start=s, end=e,
                isWord=word, reading=base.reading if len(pieces) == 1 else None,
            ))
            pos = e
        i = j + 1
    return out
