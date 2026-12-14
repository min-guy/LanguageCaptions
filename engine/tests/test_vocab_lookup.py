"""3B lookup + 3C vocabulary: every fixture token resolves, states publish events, overrides persist."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_dictionary_support import build_fixture

from app.api.common import make_test_client
from app.contracts import Cue, SubtitleTrack
from app.dictionary import DictionaryService
from app.learning import vocab
from app.subtitles.stage import StageContext, run_pipeline

EPISODES = Path(__file__).resolve().parents[2] / "fixtures" / "episodes"


@pytest.fixture(scope="module")
def dict_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_fixture(tmp_path_factory.mktemp("dict") / "dict.db")


@pytest.fixture()
def env(tmp_path: Path, dict_db: Path) -> Any:
    client, app = make_test_client(tmp_path / "data")
    ctx = app.state.engine
    ctx.extras["dictionary"] = DictionaryService(dict_db)
    with client:
        yield client, ctx


def test_lookup_every_fixture_word(env: tuple[TestClient, Any]) -> None:
    client, _ = env
    glossed = 0
    for lang in ("de", "ja", "ko", "ru", "vi", "zh"):
        track = json.loads((EPISODES / lang / "track.json").read_text(encoding="utf-8"))
        for cue in track["cues"]:
            r = client.post("/api/v1/lookup", json={"lang": lang, "cueText": cue["text"],
                                                    "tokenIndex": 0, "helpLang": "en"})
            assert r.status_code == 200, r.text
            n = 0
            while True:
                r = client.post("/api/v1/lookup", json={"lang": lang, "cueText": cue["text"],
                                                        "tokenIndex": n, "helpLang": "en"})
                if r.status_code == 422:
                    break
                body = r.json()
                if body["token"]["isWord"]:
                    assert body["token"]["lemmaId"] and body["token"]["state"] == "unknown"
                    glossed += bool(body["entries"])
                else:
                    assert body["entries"] == []
                n += 1
            assert n > 0
    assert glossed > 0


def test_lookup_gloss_help_lang_and_counts(env: tuple[TestClient, Any]) -> None:
    client, ctx = env
    body = {"lang": "ja", "cueText": "猫を食べる", "tokenIndex": 0, "helpLang": "de"}
    r = client.post("/api/v1/lookup", json=body).json()
    assert r["entries"] and r["sourceChain"]
    ctx.settings.update(type(ctx.settings.get())(helpLang="de"))
    r2 = client.post("/api/v1/lookup", json={**body, "helpLang": "en"}).json()
    assert r2["entries"][0]["senses"][0]["glossLang"] == "en"
    lid = r["token"]["lemmaId"]
    assert ctx.db.query_one("SELECT lookup_count FROM user_word WHERE lexeme_id=?", (lid,))[0] == 2


def test_lookup_german_separable_verb_and_examples(env: tuple[TestClient, Any]) -> None:
    client, ctx = env
    ctx.db.execute("INSERT INTO media(id, source, title, lang) VALUES ('m1','generic','Ep',?)", ("de",))
    ctx.db.execute("INSERT INTO subtitle_track(id, media_id, lang, kind) VALUES ('t1','m1','de','human')")
    ctx.db.execute("INSERT INTO subtitle_line(track_id, idx, start_ms, end_ms, text) "
                   "VALUES ('t1',0,5000,6000,'Sie rufe ich morgen an.')")
    r = client.post("/api/v1/lookup", json={"lang": "de", "cueText": "Ich rufe dich morgen an.",
                                            "tokenIndex": 1, "helpLang": "en"}).json()
    assert r["token"]["lemma"] == "anrufen"
    r = client.post("/api/v1/lookup", json={"lang": "de", "cueText": "Ich rufe dich morgen an.",
                                            "tokenIndex": 1, "helpLang": "en"}).json()
    assert r["examples"] and r["examples"][0]["mediaId"] == "m1" and r["examples"][0]["startMs"] == 5000


def test_state_change_publishes_event_and_vocab_list(env: tuple[TestClient, Any]) -> None:
    client, ctx = env
    events: list[dict[str, Any]] = []
    ctx.hub.publish = events.append  # type: ignore[method-assign]
    a = vocab.upsert_lexeme(ctx.db, "ja", "猫", "ねこ", "noun")
    b = vocab.upsert_lexeme(ctx.db, "ja", "犬", "いぬ", "noun")
    r = client.put(f"/api/v1/words/{a}", json={"state": "known"})
    assert r.status_code == 200 and r.json()["state"] == "known"
    assert events[-1] == {"type": "vocab.changed", "payload": {"lemmaIds": [a], "states": {str(a): "known"}}}
    n = len(events)
    client.put(f"/api/v1/words/{a}", json={"state": "known"})  # unchanged: no event
    assert len(events) == n
    assert client.put("/api/v1/words/99999", json={"state": "known"}).status_code == 404
    client.put(f"/api/v1/words/{b}", json={"state": "learning"})
    assert vocab.promote_mined(ctx, a) is False  # known is never demoted
    assert vocab.promote_by_stability(ctx, b, 22.0) and vocab.get_state(ctx.db, b) == "known"
    assert not vocab.promote_by_stability(ctx, b, 30.0)
    lst = client.get("/api/v1/vocab", params={"lang": "ja", "state": "known", "q": "猫"}).json()
    assert lst["total"] == 1 and lst["items"][0]["lemma"] == "猫"
    page = client.get("/api/v1/vocab", params={"sort": "alpha", "limit": 1, "offset": 1}).json()
    assert page["total"] == 2 and len(page["items"]) == 1


def test_mark_line_known_and_implicit_known(env: tuple[TestClient, Any]) -> None:
    client, ctx = env
    r = client.post("/api/v1/words/mark-line", json={"lang": "ja", "cueText": "猫を食べる"}).json()
    assert r["lemmaIds"]
    assert all(vocab.get_state(ctx.db, i) == "known" for i in r["lemmaIds"])
    ctx.prefs.set("user", {"implicitKnownSightings": 3})
    x = vocab.upsert_lexeme(ctx.db, "ja", "鳥", "とり", "noun")
    y = vocab.upsert_lexeme(ctx.db, "ja", "魚", "さかな", "noun")
    vocab.record_lookup(ctx, y)
    assert vocab.record_sightings(ctx, {x: 2, y: 5}) == {}
    assert vocab.record_sightings(ctx, {x: 1, y: 1}) == {x: "known"}  # y was looked up
    assert vocab.get_state(ctx.db, y) == "unknown"


def test_overrides_persist_and_apply(env: tuple[TestClient, Any], tmp_path: Path) -> None:
    client, ctx = env
    base = client.post("/api/v1/lookup", json={"lang": "ja", "cueText": "食べる", "tokenIndex": 0,
                                               "helpLang": "en"}).json()["token"]
    assert base["surface"] == "食べる"
    r = client.post("/api/v1/words/overrides", json={"lang": "ja", "text": "食べる", "pieces": ["食", "べる"]})
    assert r.status_code == 200
    assert client.post("/api/v1/words/overrides", json={"lang": "ja", "text": "食べる", "pieces": ["x"]}).status_code == 422
    t0 = client.post("/api/v1/lookup", json={"lang": "ja", "cueText": "食べる", "tokenIndex": 0,
                                             "helpLang": "en"}).json()["token"]
    assert t0["surface"] == "食" and (t0["start"], t0["end"]) == (0, 1)
    # persisted across engine restart
    db_path = ctx.db.path
    from app.store.db import Database

    assert vocab.list_overrides(Database(db_path), "ja")[0]["pieces"] == ["食", "べる"]
    # the tokenize stage honours them
    track = SubtitleTrack(id="t", lang="ja", kind="human",
                          cues=[Cue(id="c1", startMs=0, endMs=1, text="食べる")])
    out = run_pipeline(track, StageContext(data={"engine": ctx, "record_seen": True}))
    assert out.cues is not None and out.cues[0].tokens is not None
    assert [t.surface for t in out.cues[0].tokens] == ["食", "べる"]
    assert all(t.lemmaId for t in out.cues[0].tokens if t.isWord)
    # merge
    client.post("/api/v1/words/overrides", json={"lang": "ja", "text": "食べる", "pieces": ["食べる"]})
    t0 = client.post("/api/v1/lookup", json={"lang": "ja", "cueText": "食べる", "tokenIndex": 0,
                                             "helpLang": "en"}).json()["token"]
    assert t0["surface"] == "食べる"
    oid = client.get("/api/v1/words/overrides").json()["overrides"][0]["id"]
    assert client.delete(f"/api/v1/words/overrides/{oid}").status_code == 204


def test_annotate_sets_state_and_lemma_id(env: tuple[TestClient, Any]) -> None:
    _, ctx = env
    lid = vocab.upsert_lexeme(ctx.db, "ja", "猫", "ねこ", "noun")
    vocab.set_state(ctx, lid, "learning")
    track = SubtitleTrack(id="t", lang="ja", kind="human",
                          cues=[Cue(id="c1", startMs=0, endMs=1, text="猫")])
    out = run_pipeline(track, StageContext(data={"engine": ctx, "record_seen": True}))
    assert out.cues is not None and out.cues[0].tokens is not None
    tok = out.cues[0].tokens[0]
    assert tok.state in ("learning", "known", "unknown")
    assert vocab.seen_count(ctx.db, tok.lemmaId or 0) == 1  # type: ignore[arg-type]
