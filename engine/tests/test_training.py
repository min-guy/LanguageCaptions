"""Training: frequency ranks, subtitle search, a word's lines + audio, almost-understood sentences, dictation,
phrases, the daily goal and pitch accent in lookups."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_dictionary_support import build_fixture

from app.api.common import make_test_client
from app.contracts import Cue, MediaRef, SubtitleTrack, Token
from app.dictionary.service import DictionaryService
from app.learning import vocab
from app.subtitles.store import save_track


def _line(db: Any, lang: str, text: str, words: list[str]) -> Cue:
    toks, pos = [], 0
    for w in words:
        s = text.index(w, pos)
        lid = vocab.upsert_lexeme(db, lang, w)
        toks.append(Token(surface=w, lemma=w, lemmaId=lid, pos="noun", start=s, end=s + len(w), isWord=True))
        pos = s + len(w)
    return Cue(id=text, startMs=0, endMs=0, text=text, tokens=toks)


@pytest.fixture()
def rig(tmp_path: Path) -> Any:
    client, app = make_test_client(tmp_path / "data")
    ctx = app.state.engine
    ctx.extras["dictionary"] = DictionaryService(build_fixture(tmp_path / "dict.db"))
    video = tmp_path / "ep1.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=12",
                    "-f", "lavfi", "-i", "color=c=black:s=64x48:d=12", "-shortest", "-c:a", "aac", str(video)],
                   check=True)
    ctx.media.upsert(MediaRef(mediaId="m1", source="local", title="Show"), "ja")
    ctx.db.execute("UPDATE media SET local_path=? WHERE id='m1'", (str(video),))
    ctx.media.upsert(MediaRef(mediaId="m2", source="generic", title="Stream"), "ja")
    lines = [
        ("私 猫 食べる", ["私", "猫", "食べる"]),  # one unknown (猫) once the rest are known
        ("私 今日 食べる 猫", ["私", "今日", "食べる", "猫"]),  # two unknown
        ("今日 私 食べる", ["今日", "私", "食べる"]),  # one unknown (今日)
    ]
    cues = []
    for i, (text, words) in enumerate(lines):
        c = _line(ctx.db, "ja", text, words)
        cues.append(c.model_copy(update={"id": f"c{i}", "startMs": i * 3000 + 500, "endMs": i * 3000 + 2500}))
    save_track(ctx.db, "m1", SubtitleTrack(id="t1", lang="ja", kind="human", cues=cues))
    en = [Cue(id="e0", startMs=400, endMs=2600, text="I eat the cat")]
    save_track(ctx.db, "m1", SubtitleTrack(id="t1en", lang="en", kind="human", cues=en))
    save_track(ctx.db, "m2", SubtitleTrack(id="t2", lang="ja", kind="human", cues=[
        _line(ctx.db, "ja", "猫 私 日本", ["猫", "私", "日本"]).model_copy(update={"id": "s0", "startMs": 0,
                                                                              "endMs": 900})]))
    for w in ("私", "食べる", "日本"):
        vocab.set_state(ctx, vocab.upsert_lexeme(ctx.db, "ja", w), "known")
    with client:
        yield client, ctx


def test_search_every_line_with_translation_and_audio(rig: Any) -> None:
    client, _ = rig
    r = client.get("/api/v1/lines/search", params={"q": "猫"}).json()
    assert r["total"] == 3
    first = r["items"][0]
    assert first["mediaTitle"] == "Show" and first["audioPath"].startswith("/api/v1/clips/m1/audio?")
    assert first["translation"] == "I eat the cat"  # the English line playing at the same time
    assert r["items"][-1]["audioPath"] is None  # streamed video: no local file to cut audio from
    assert client.get("/api/v1/lines/search", params={"q": "  "}).json() == {"items": [], "total": 0}
    audio = client.get(first["audioPath"])
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/ogg" and len(audio.content) > 500
    assert client.get("/api/v1/clips/m1/audio", params={"startMs": 0, "endMs": 60_000}).status_code == 422
    assert client.get("/api/v1/clips/m2/audio", params={"startMs": 0, "endMs": 900}).status_code == 404



def test_downloaded_copy_gives_the_streamed_original_audio(rig: Any) -> None:
    """A download is its own media row linked as an offline copy; the subtitles stay on the streamed original."""
    from app.media.identity import link

    client, ctx = rig
    video = ctx.db.query_one("SELECT local_path FROM media WHERE id='m1'")["local_path"]
    ctx.media.upsert(MediaRef(mediaId="dl", source="local", title="Episode 1"), None)
    ctx.db.execute("UPDATE media SET local_path=? WHERE id='dl'", (video,))
    link(ctx, "dl", "m2", "offline_copy")
    hit = next(x for x in client.get("/api/v1/lines/search", params={"q": "日本"}).json()["items"]
               if x["mediaId"] == "m2")
    assert hit["audioPath"] and client.get(hit["audioPath"]).status_code == 200
    items = client.get("/api/v1/practice/dictation", params={"lang": "ja", "limit": 10}).json()["items"]
    assert any(x["mediaId"] == "m2" for x in items)
    cat = vocab.upsert_lexeme(ctx.db, "ja", "猫")
    card = client.post("/api/v1/cards", json={"template": "cloze", "lemmaId": cat, "sentence": "猫 私 日本",
                                              "media": {"mediaId": "m2", "source": "generic"},
                                              "startMs": 0, "endMs": 900}).json()
    assert card["card"]["audioPath"]  # cut from the linked download


def test_word_lines_playable_first(rig: Any) -> None:
    client, ctx = rig
    cat = vocab.upsert_lexeme(ctx.db, "ja", "猫")
    r = client.get(f"/api/v1/lines/word/{cat}").json()
    assert r["total"] == 3 and r["items"][0]["audioPath"] and r["items"][-1]["audioPath"] is None
    nichi = vocab.upsert_lexeme(ctx.db, "ja", "日本")
    assert [x["text"] for x in client.get(f"/api/v1/lines/word/{nichi}").json()["items"]] == ["猫 私 日本"]


def test_almost_understood_sentences(rig: Any) -> None:
    client, _ = rig
    r = client.get("/api/v1/lines/almost-understood", params={"lang": "ja"}).json()
    words = {x["word"]["lemma"]: x for x in r["items"]}
    assert set(words) == {"猫", "今日"}  # the line with two unknown words is left out
    cat = words["猫"]
    assert cat["word"]["occurrences"] == 2 and cat["audioPath"]  # the playable line wins over the stream's
    assert cat["text"][cat["word"]["start"]:cat["word"]["end"]] == "猫"
    assert client.get("/api/v1/lines/almost-understood").status_code == 422  # no study language set


def test_dictation_and_daily_goal(rig: Any) -> None:
    client, _ = rig
    items = client.get("/api/v1/practice/dictation", params={"lang": "ja", "limit": 5}).json()["items"]
    assert items and all(x["audioPath"] for x in items)
    lines = [x for x in items if x.get("tiles")]
    assert lines and all("".join(x["tiles"]) == x["text"].replace(" ", "") or x["tiles"] == x["text"].split() for x in lines)
    assert all(not set(x["extraTiles"]) & set(x["tiles"]) for x in lines)
    gaps = [x for x in items if x.get("gap")]
    assert gaps and all(x["text"][x["gap"]["start"]:x["gap"]["end"]] == x["gap"]["answer"] for x in gaps)
    assert all(x["gap"]["answer"] in x["gap"]["options"] and len(set(x["gap"]["options"])) == len(x["gap"]["options"]) >= 2
               for x in gaps)
    assert client.post("/api/v1/practice/result", json={"kind": "dictation", "correct": True}).status_code == 204
    assert client.post("/api/v1/practice/result", json={"kind": "dictation", "correct": False}).status_code == 204
    assert client.post("/api/v1/practice/result", json={"kind": "x", "correct": True}).status_code == 422
    g = client.get("/api/v1/goal").json()
    assert g["target"] == 30 and g["today"]["dictation"] == 2 and g["today"]["dictationCorrect"] == 1
    assert g["points"] == 3 and not g["met"] and len(g["days"]) == 14
    g = client.put("/api/v1/goal", json={"target": 3}).json()
    assert g["target"] == 3 and g["met"] and g["streakDays"] == 1


def test_phrases(rig: Any) -> None:
    client, _ = rig
    p = client.post("/api/v1/phrases", json={"lang": "ja", "text": " 食べる  猫 "}).json()
    assert p["text"] == "食べる 猫" and p["state"] == "learning"
    assert client.get("/api/v1/phrases", params={"lang": "ja"}).json()["items"][0]["lemmaId"] == p["lemmaId"]
    assert client.get("/api/v1/goal").json()["today"]["newWords"] == 1  # starting a phrase counts
    assert client.post("/api/v1/phrases", json={"lang": "ja", "text": "x"}).status_code == 422
    assert client.delete(f"/api/v1/phrases/{p['lemmaId']}").status_code == 204
    assert client.get("/api/v1/phrases").json()["items"] == []


def test_frequency_ranks_and_pitch(rig: Any) -> None:
    client, ctx = rig
    v = client.get("/api/v1/vocab", params={"lang": "ja", "sort": "freq"}).json()["items"]
    ranks = [x.get("freqRank") for x in v]
    assert any(ranks) and ranks == sorted(ranks, key=lambda r: (r is None, r or 0))
    hit = ctx.extras["dictionary"].lookup("ja", "食べる", "en")
    assert hit.entries[0].pitch == [2]
    assert ctx.extras["dictionary"].pitch("あ") == [1]  # kana word
    assert ctx.extras["dictionary"].pitch("テスト") is None


def test_grammar_bits_are_not_the_new_word(rig: Any) -> None:
    client, ctx = rig
    toks = []
    text = "私 の 猫 's"
    for w, pos, s in (("私", "pron", 0), ("の", "part", 2), ("猫", "noun", 4), ("'s", "x", 6)):
        lid = vocab.upsert_lexeme(ctx.db, "ja", w, "", pos if pos in ("part", "x") else "")  # same 私/猫 as the rig
        toks.append(Token(surface=w, lemma=w, lemmaId=lid, pos=pos,
                          start=s, end=s + len(w), isWord=True))
    toks.insert(0, Token(surface="日本", lemma="日本", lemmaId=vocab.upsert_lexeme(ctx.db, "ja", "日本"), pos="noun",
                         start=0, end=0, isWord=True))
    save_track(ctx.db, "m1", SubtitleTrack(id="t3", lang="ja", kind="human", cues=[
        Cue(id="x", startMs=9000, endMs=9900, text=text, tokens=toks)]))
    r = client.get("/api/v1/lines/almost-understood", params={"lang": "ja"}).json()
    assert {x["word"]["lemma"] for x in r["items"]} == {"猫", "今日"}  # の and 's neither block nor count
    assert next(x for x in r["items"] if x["word"]["lemma"] == "猫")["word"]["occurrences"] == 3


def test_dictionary_phrases_are_not_saved_phrases(rig: Any) -> None:
    client, ctx = rig
    vocab.upsert_lexeme(ctx.db, "zh", "一石二鳥", "", "phrase")  # a Chinese idiom from the dictionary
    assert client.get("/api/v1/phrases").json()["items"] == []


def test_gap_can_be_any_word() -> None:
    """Content words are favoured, but particles, endings and names can be the gap too."""
    from app.learning.training import _gap

    text = "猫が好き"
    words = [{"surface": "猫", "lemma": "猫", "lemmaId": 1, "pos": "noun", "start": 0, "end": 1},
             {"surface": "が", "lemma": "が", "lemmaId": 2, "pos": "part", "start": 1, "end": 2},
             {"surface": "好き", "lemma": "好き", "lemmaId": 3, "pos": "adj", "start": 2, "end": 4}]
    seen = {_gap(words, text, {}, {})["answer"] for _ in range(300)}  # type: ignore[index]
    assert seen == {"猫", "が", "好き"}
    assert _gap(words, text, {2: "learning"}, {})["answer"] == "が"  # type: ignore[index]
    assert _gap(words[1:2], text, {}, {})["answer"] == "が"  # type: ignore[index]
