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


# -- daily goal ------------------------------------------------------------------------------------
# Points per kind of study, so every way of studying counts toward one daily target (like LingQ's coins).
GOAL_POINTS = {"reviews": 1, "newWords": 2, "cards": 3, "minutes": 1, "dictation": 1, "dictationCorrect": 1}
DEFAULT_GOAL = 30


def goal_target(settings: Any) -> int:
    """Daily goal in points (settings.user.dailyGoal)."""
    try:
        v = int((settings.get().user or {}).get("dailyGoal", DEFAULT_GOAL))
    except (TypeError, ValueError):
        return DEFAULT_GOAL
    return max(v, 1)


def day_breakdown(db: Any, days: int) -> dict[str, dict[str, int]]:
    """Per local day (last `days`): reviews, newWords (words started: state → learning), cards made, minutes
    watched, dictation lines written and how many were right."""
    start = date.fromisoformat(today()) - timedelta(days=days - 1)
    since = (start - timedelta(days=1)).isoformat()
    by: dict[str, dict[str, int]] = {}

    def add(d: str, k: str, n: int = 1) -> None:
        if d >= start.isoformat():
            by.setdefault(d, {})[k] = by.get(d, {}).get(k, 0) + n

    for r in db.query("SELECT reviewed_at FROM review_log WHERE reviewed_at >= ?", (since,)):
        add(_local_day(r["reviewed_at"]), "reviews")
    for r in db.query("SELECT created_at FROM card WHERE created_at >= ?", (since,)):
        add(_local_day(r["created_at"]), "cards")
    # implicit "probably known" promotions are not study: only words someone started learning count
    for r in db.query("SELECT lexeme_id, MIN(at) AS at FROM word_event WHERE state='learning' GROUP BY lexeme_id "
                      "HAVING MIN(at) >= ?", (since,)):
        add(_local_day(r["at"]), "newWords")
    names = {"watch_ms": "minutes", "dictation": "dictation", "dictation_ok": "dictationCorrect"}
    for r in db.query("SELECT day, kind, amount FROM activity_day WHERE day >= ? AND kind IN "
                      "('watch_ms','dictation','dictation_ok')", (start.isoformat(),)):
        add(r["day"], names[r["kind"]], int(r["amount"]) // 60000 if r["kind"] == "watch_ms" else int(r["amount"]))
    return by


def points(counts: dict[str, int]) -> int:
    return sum(GOAL_POINTS[k] * v for k, v in counts.items() if k in GOAL_POINTS)


def goal(db: Any, settings: Any, history: int = 14) -> dict[str, Any]:
    """Today's points against the daily goal, the streak of days it was met, and the last `history` days."""
    target = goal_target(settings)
    by = day_breakdown(db, 366)
    d0 = date.fromisoformat(today())
    todays = by.get(d0.isoformat(), {})
    streak, d = 0, d0
    if points(by.get(d.isoformat(), {})) < target:
        d -= timedelta(days=1)  # today isn't done yet: the streak is still alive
    while points(by.get(d.isoformat(), {})) >= target:
        streak += 1
        d -= timedelta(days=1)
    days = [(d0 - timedelta(days=i)).isoformat() for i in range(history - 1, -1, -1)]
    return {
        "target": target, "points": points(todays), "met": points(todays) >= target, "streakDays": streak,
        "today": {k: todays.get(k, 0) for k in GOAL_POINTS}, "pointsPer": GOAL_POINTS,
        "days": [{"date": x, "points": points(by.get(x, {}))} for x in days],
    }
