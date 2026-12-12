from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.api.common import EngineContext, make_test_client
from app.learning import srs


def test_review_api_empty_and_errors(tmp_path: Path) -> None:
    client, _ = make_test_client(tmp_path)
    r = client.get("/api/v1/review/next")
    assert r.status_code == 200 and r.json() == {"card": None, "dueCount": 0, "newCount": 0}
    assert client.post("/api/v1/review/nope", json={"rating": "good"}).status_code == 404
    assert client.post("/api/v1/review/nope", json={"rating": "meh"}).status_code == 422
    assert client.get("/api/v1/review/progress").json() == {"languages": []}


def test_50_card_session(tmp_path: Path) -> None:
    client, app = make_test_client(tmp_path)
    ctx: EngineContext = app.state.engine
    ctx.settings.update(__import__("app.contracts", fromlist=["Settings"]).Settings(
        user={"review": {"default": {"newPerDay": 50}}}))
    for i in range(50):
        ctx.db.execute("INSERT INTO lexeme(id, lang, lemma) VALUES (?,?,?)", (i + 1, "de", f"w{i}"))
        ctx.db.execute(
            "INSERT INTO card(id, lexeme_id, template, sentence, created_at) VALUES (?,?,?,?,?)",
            (f"c{i:02d}", i + 1, "sentence", f"Satz {i}", f"2026-01-01T00:00:{i:02d}.000Z"),
        )
    first = client.get("/api/v1/review/next").json()
    assert first["newCount"] == 50 and first["card"]["id"] == "c00"
    seen = []
    ratings = ["good", "easy", "hard", "good", "again"]
    cur = first["card"]
    for i in range(50):
        assert cur is not None
        seen.append(cur["id"])
        r = client.post(f"/api/v1/review/{cur['id']}", json={"rating": ratings[i % 5], "durationMs": 900})
        assert r.status_code == 200, r.text
        assert datetime.fromisoformat(r.json()["nextDueAt"]) > datetime.now(UTC) - timedelta(seconds=5)
        cur = r.json().get("next")
        if cur is not None and cur["id"] in seen and cur["id"] != seen[-1]:
            pass
    assert len(set(seen)) == 50  # every card shown once before any 'again' resurfaces
    n = ctx.db.query_one("SELECT COUNT(*) AS n FROM review_log")["n"]  # type: ignore[index]
    assert n == 50
    prog = client.get("/api/v1/review/progress").json()["languages"][0]
    assert prog["lang"] == "de" and prog["newDone"] == 50
    assert srs.next_card(ctx)[2] == 0
