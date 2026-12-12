from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.api.common import EngineContext, make_test_client
from app.learning import srs


def make(tmp_path: Path, n: int = 3, lang: str = "ja") -> tuple[EngineContext, list[str]]:
    _, app = make_test_client(tmp_path)
    ctx: EngineContext = app.state.engine
    ids = []
    for i in range(n):
        ctx.db.execute("INSERT INTO lexeme(id, lang, lemma) VALUES (?,?,?)", (i + 1, lang, f"w{i}"))
        ctx.db.execute(
            "INSERT INTO card(id, lexeme_id, template, sentence, created_at) VALUES (?,?,?,?,?)",
            (f"c{i}", i + 1, "sentence", f"s{i}", f"2026-01-01T00:00:0{i % 10}.000Z"),
        )
        ids.append(f"c{i}")
    return ctx, ids


def test_intervals_grow_and_log(tmp_path: Path) -> None:
    ctx, _ = make(tmp_path, 1)
    t = datetime(2026, 6, 1, 12, tzinfo=UTC)
    due1, _ = srs.answer(ctx, "c0", "good", 1200, now=t)
    assert due1 > t
    t2 = due1 + timedelta(seconds=1)
    due2, _ = srs.answer(ctx, "c0", "good", now=t2)
    t3 = due2 + timedelta(seconds=1)
    due3, _ = srs.answer(ctx, "c0", "easy", now=t3)
    assert (due3 - t3) > (due2 - t2) > (due1 - t)
    rows = ctx.db.query("SELECT rating, fsrs_state_json FROM review_log ORDER BY id")
    assert [r["rating"] for r in rows] == [3, 3, 4] and "stability" in rows[-1]["fsrs_state_json"]


def test_again_is_sooner_than_easy(tmp_path: Path) -> None:
    ctx, _ = make(tmp_path, 2)
    t = datetime(2026, 6, 1, 12, tzinfo=UTC)
    again, _ = srs.answer(ctx, "c0", "again", now=t)
    easy, _ = srs.answer(ctx, "c1", "easy", now=t)
    assert again < easy


def test_stability_promotes_to_known(tmp_path: Path) -> None:
    ctx, _ = make(tmp_path, 1)
    t = datetime(2026, 1, 1, tzinfo=UTC)
    promoted = False
    for _ in range(12):
        due, promoted = srs.answer(ctx, "c0", "easy", now=t)
        t = due + timedelta(minutes=1)
        if promoted:
            break
    assert promoted
    assert ctx.db.query_one("SELECT state FROM user_word WHERE lexeme_id=1")["state"] == "known"  # type: ignore[index]


def test_daily_limits_per_language(tmp_path: Path) -> None:
    ctx, _ = make(tmp_path, 5)
    ctx.settings.update(__import__("app.contracts", fromlist=["Settings"]).Settings(
        user={"review": {"ja": {"newPerDay": 2}}}))
    now = datetime.now(UTC)
    card, due, new = srs.next_card(ctx, now)
    assert card is not None and due == 0 and new == 2
    srs.answer(ctx, "c0", "good", now=now)
    srs.answer(ctx, "c1", "good", now=now)
    # limit consumed: remaining new cards are not offered; learning cards are due later
    assert srs.next_card(ctx, now)[0] is None
    p = srs.progress(ctx, now)
    assert p[0]["newDone"] == 2 and p[0]["newLimit"] == 2
    # a card first reviewed yesterday counts as a review, not new, and respects the reviews limit
    tomorrow = now + timedelta(days=1, hours=1)
    assert srs.next_card(ctx, tomorrow)[0] is not None
