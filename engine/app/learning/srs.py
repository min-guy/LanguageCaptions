"""FSRS scheduling (py-fsrs), review queue with per-language daily limits, review_log."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fsrs import Card as FsrsCard
from fsrs import Rating, Scheduler

from app.api.common import ApiError, EngineContext
from app.contracts import Card
from app.learning import cards as cards_logic

KNOWN_STABILITY_DAYS = 21.0
DEFAULT_NEW_PER_DAY = 20
DEFAULT_REVIEWS_PER_DAY = 200
_RATINGS = {"again": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}
_TS = "%Y-%m-%dT%H:%M:%S.%fZ"

scheduler = Scheduler()


def _ts(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime(_TS)


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


def day_start(now: datetime) -> datetime:
    """Start of the user's local day, as UTC."""
    local = now.astimezone()
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


@dataclass
class Limits:
    """Daily review limits."""
    new_per_day: int
    reviews_per_day: int


def limits_for(ctx: EngineContext, lang: str) -> Limits:
    """Daily limits from settings.user.review: {"default": {...}, "<lang>": {"newPerDay", "reviewsPerDay"}}."""
    user = ctx.settings.get().user or {}
    raw = user.get("review")
    review: dict[str, Any] = raw if isinstance(raw, dict) else {}
    merged: dict[str, Any] = {**(review.get("default") or {}), **(review.get(lang) or {})}

    def num(key: str, default: int) -> int:
        v = merged.get(key, default)
        return max(int(v), 0) if isinstance(v, (int, float)) and not isinstance(v, bool) else default

    return Limits(num("newPerDay", DEFAULT_NEW_PER_DAY), num("reviewsPerDay", DEFAULT_REVIEWS_PER_DAY))


def _rows(ctx: EngineContext) -> list[Any]:
    return ctx.db.query(
        "SELECT c.id, c.created_at, COALESCE(l.lang, m.lang, '') AS lang, "
        "(SELECT fsrs_state_json FROM review_log r WHERE r.card_id=c.id ORDER BY r.id DESC LIMIT 1) AS st "
        "FROM card c LEFT JOIN lexeme l ON l.id=c.lexeme_id LEFT JOIN media m ON m.id=c.media_id "
        "ORDER BY c.created_at, c.id"
    )


def _today_counts(ctx: EngineContext, since: datetime) -> dict[str, dict[str, int]]:
    """Per language: cards first reviewed today (new) and reviews of older cards today."""
    out: dict[str, dict[str, int]] = {}
    rows = ctx.db.query(
        "SELECT COALESCE(l.lang, m.lang, '') AS lang, r.card_id, "
        "(SELECT MIN(r2.id) FROM review_log r2 WHERE r2.card_id=r.card_id) AS first_id, r.id AS rid "
        "FROM review_log r JOIN card c ON c.id=r.card_id LEFT JOIN lexeme l ON l.id=c.lexeme_id "
        "LEFT JOIN media m ON m.id=c.media_id WHERE r.reviewed_at >= ?",
        (_ts(since),),
    )
    for r in rows:
        d = out.setdefault(r["lang"], {"new": 0, "reviews": 0})
        if r["rid"] == r["first_id"]:
            d["new"] += 1
        else:
            # A repeat of a card first seen today (learning step) is not a daily "review".
            first = ctx.db.query_one("SELECT reviewed_at FROM review_log WHERE id=?", (r["first_id"],))
            if first and first["reviewed_at"] < _ts(since):
                d["reviews"] += 1
    return out


@dataclass
class Queue:
    """Today's review queue: due and new cards."""
    due: list[tuple[datetime, str, str]]  # (due, card id, lang)
    new: list[tuple[str, str]]  # (card id, lang)
    progress: dict[str, dict[str, int]]


def build_queue(ctx: EngineContext, now: datetime | None = None) -> Queue:
    """Collect due and new cards within today's limits."""
    t = _now(now)
    start = day_start(t)
    today = _today_counts(ctx, start)
    first_today: set[str] = {
        r["card_id"]
        for r in ctx.db.query(
            "SELECT card_id FROM review_log GROUP BY card_id HAVING MIN(reviewed_at) >= ?", (_ts(start),)
        )
    }
    due: list[tuple[datetime, str, str]] = []
    new: list[tuple[str, str]] = []
    left_new: dict[str, int] = {}
    left_rev: dict[str, int] = {}
    for row in _rows(ctx):
        lang = row["lang"]
        if lang not in left_new:
            lim = limits_for(ctx, lang)
            counts = today.get(lang, {"new": 0, "reviews": 0})
            left_new[lang] = max(lim.new_per_day - counts["new"], 0)
            left_rev[lang] = max(lim.reviews_per_day - counts["reviews"], 0)
        if row["st"] is None:
            if left_new[lang] > 0:
                left_new[lang] -= 1
                new.append((row["id"], lang))
            continue
        due_at = datetime.fromisoformat(json.loads(row["st"])["due"])
        if due_at > t:
            continue
        if row["id"] in first_today:  # learning-step repeat of a card started today: always allowed
            due.append((due_at, row["id"], lang))
        elif left_rev[lang] > 0:
            left_rev[lang] -= 1
            due.append((due_at, row["id"], lang))
    due.sort()
    return Queue(due, new, today)


def next_card(ctx: EngineContext, now: datetime | None = None) -> tuple[Card | None, int, int]:
    """(card or None, dueCount, newCount) honouring the daily limits."""
    q = build_queue(ctx, now)
    cid = q.due[0][1] if q.due else (q.new[0][0] if q.new else None)
    card = cards_logic.get_card(ctx, cid) if cid else None
    return card, len(q.due), len(q.new)


def progress(ctx: EngineContext, now: datetime | None = None) -> list[dict[str, Any]]:
    """Per-language daily progress (local model; no contract type yet)."""
    q = build_queue(ctx, now)
    langs = {r["lang"] for r in _rows(ctx)} | set(q.progress)
    out = []
    for lang in sorted(langs):
        lim = limits_for(ctx, lang)
        c = q.progress.get(lang, {"new": 0, "reviews": 0})
        out.append({
            "lang": lang, "newDone": c["new"], "reviewsDone": c["reviews"],
            "newLimit": lim.new_per_day, "reviewsLimit": lim.reviews_per_day,
            "dueRemaining": sum(1 for d in q.due if d[2] == lang),
            "newRemaining": sum(1 for n in q.new if n[1] == lang),
        })
    return out


def _state(ctx: EngineContext, card_id: str) -> FsrsCard:
    row = ctx.db.query_one(
        "SELECT fsrs_state_json FROM review_log WHERE card_id=? ORDER BY id DESC LIMIT 1", (card_id,)
    )
    return FsrsCard.from_dict(json.loads(row["fsrs_state_json"])) if row and row["fsrs_state_json"] else FsrsCard()


def answer(
    ctx: EngineContext, card_id: str, rating: str, duration_ms: int | None = None,
    now: datetime | None = None,
) -> tuple[datetime, bool]:
    """Apply a rating; returns (next due, promoted-to-known)."""
    row = cards_logic.get_card_row(ctx, card_id)
    t = _now(now)
    try:
        new_state, _log = scheduler.review_card(
            _state(ctx, card_id), _RATINGS[rating], review_datetime=t, review_duration=duration_ms
        )
    except KeyError as e:
        raise ApiError(422, "bad_rating", f"unknown rating {rating!r}") from e
    ctx.db.insert(
        "INSERT INTO review_log(card_id, reviewed_at, rating, fsrs_state_json) VALUES (?,?,?,?)",
        (card_id, _ts(t), int(_RATINGS[rating]), json.dumps(new_state.to_dict())),
    )
    promoted = False
    if row["lexeme_id"] is not None:
        from app.learning import vocab

        promoted = vocab.promote_by_stability(ctx, row["lexeme_id"], new_state.stability)
    return new_state.due, promoted
