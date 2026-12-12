"""7D: activity counters and the /stats aggregation."""

from __future__ import annotations

import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.contracts import StatsDay, StatsResponse


def today() -> str:
    """Today's date in local time (YYYY-MM-DD)."""
    return datetime.now(UTC).astimezone().date().isoformat()


def bump(db: Any, kind: str, amount: int = 1, day: str | None = None) -> None:
    """Add to a daily counter (lookups, mined, reviews, watch ms…)."""
    db.execute(
        "INSERT INTO activity_day(day, kind, amount) VALUES (?,?,?) "
        "ON CONFLICT(day, kind) DO UPDATE SET amount=amount+excluded.amount",
        (day or today(), kind, int(amount)),
    )


_last_play: dict[str, tuple[float, float]] = {}  # session -> (wall s, media ms) of the last playing report


def on_playback(db: Any, session_id: str, media_ms: float, rate: float, paused: bool) -> None:
    """Accumulate watch time from consecutive playing reports (gaps > 3 s are not counted)."""
    now = time.monotonic()
    prev = _last_play.get(session_id)
    if paused:
        _last_play.pop(session_id, None)
    else:
        _last_play[session_id] = (now, media_ms)
    if prev and not paused:
        dt = now - prev[0]
        if 0 < dt <= 3.0 and 0 <= media_ms - prev[1] <= 3000 * max(rate, 1.0):
            bump(db, "watch_ms", round(dt * 1000))


def _local_day(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone().date().isoformat()
    except ValueError:
        return iso[:10]


def stats(db: Any, days: int = 90) -> StatsResponse:
    """Daily activity for the last `days` days plus totals."""
    start = date.fromisoformat(today()) - timedelta(days=days - 1)
    by: dict[str, dict[str, int]] = {}
    for r in db.query("SELECT day, kind, amount FROM activity_day WHERE day >= ?", (start.isoformat(),)):
        by.setdefault(r["day"], {})[r["kind"]] = int(r["amount"])
    since = (start - timedelta(days=1)).isoformat()
    for r in db.query("SELECT reviewed_at FROM review_log WHERE reviewed_at >= ?", (since,)):
        d = _local_day(r["reviewed_at"])
        by.setdefault(d, {})["reviews"] = by.get(d, {}).get("reviews", 0) + 1
    first: dict[int, str] = {}
    for r in db.query("SELECT lexeme_id, MIN(at) AS at FROM word_event WHERE state IN ('learning','known') "
                      "GROUP BY lexeme_id"):
        first[r["lexeme_id"]] = _local_day(r["at"])
    for d in first.values():
        by.setdefault(d, {})["new"] = by.get(d, {}).get("new", 0) + 1
    out: list[StatsDay] = []
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        v = by.get(d, {})
        out.append(StatsDay(date=d, watchedMs=v.get("watch_ms", 0), lookups=v.get("lookups", 0),
                            reviews=v.get("reviews", 0), newWords=v.get("new", 0)))
    counts = {r["state"]: int(r["n"]) for r in db.query("SELECT state, COUNT(*) AS n FROM user_word GROUP BY state")}
    cards = db.query_one("SELECT COUNT(*) AS n FROM card")
    watched = db.query_one("SELECT COALESCE(SUM(amount),0) AS n FROM activity_day WHERE kind='watch_ms'")
    review_days = {_local_day(r["reviewed_at"]) for r in db.query("SELECT reviewed_at FROM review_log")}
    streak, d0 = 0, date.fromisoformat(today())
    if d0.isoformat() not in review_days:
        d0 -= timedelta(days=1)  # today not reviewed yet: the streak is still alive
    while d0.isoformat() in review_days:
        streak += 1
        d0 -= timedelta(days=1)
    return StatsResponse(days=out, totals={  # type: ignore[arg-type]
        "knownWords": counts.get("known", 0), "learningWords": counts.get("learning", 0),
        "cards": int(cards["n"]) if cards else 0, "watchedMs": int(watched["n"]) if watched else 0,
        "reviewStreakDays": streak,
    })
