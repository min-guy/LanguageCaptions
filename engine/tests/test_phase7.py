"""Phase 7: stats (7D), comprehension/words (7A), seeding (7B)."""

from __future__ import annotations

from pathlib import Path

from app.api.common import make_test_client
from app.learning.activity import on_playback, stats


def test_stats_counts_watch_lookups_reviews_and_new_words(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import app.learning.activity as act

    client, _ = make_test_client(tmp_path / "data")
    with client:
        db = client.app.state.engine.db  # type: ignore[attr-defined]
        t = [100.0]
        monkeypatch.setattr(act.time, "monotonic", lambda: t[0])
        for i in range(11):  # 10 s of playback at 1 s reports
            on_playback(db, "s", i * 1000, 1.0, False)
            t[0] += 1.0
        on_playback(db, "s", 11000, 1.0, True)
        look = client.post("/api/v1/lookup", json={"lang": "ja", "cueText": "猫が好き", "tokenIndex": 0, "helpLang": "en"})
        lemma = look.json()["token"]["lemmaId"]
        client.put(f"/api/v1/words/{lemma}", json={"state": "known"})
        r = client.get("/api/v1/stats?days=7").json()
        day = r["days"][-1]
        assert day["watchedMs"] == 10000 and day["lookups"] == 1 and day["newWords"] == 1, day
        assert r["totals"]["knownWords"] == 1 and len(r["days"]) == 7
        assert stats(db, 1).totals.watchedMs == 10000


def test_seed_known_words(tmp_path: Path) -> None:
    import time

    from app.learning.seed import estimate

    assert estimate([{"band": 100, "known": True}, {"band": 250, "known": True}, {"band": 500, "known": False}]) == 250
    client, _ = make_test_client(tmp_path / "data")
    with client:
        q = client.get("/api/v1/words/seed/quiz?lang=ja").json()["items"]
        if not q:
            return  # no dictionary installed in this environment
        t = time.time()
        r = client.post("/api/v1/words/seed", json={"lang": "ja", "topN": 1000}).json()
        assert r["marked"] > 500 and time.time() - t < 180
        look = client.post("/api/v1/lookup", json={"lang": "ja", "cueText": "何ですか", "tokenIndex": 0, "helpLang": "en"}).json()
        assert look["token"]["state"] == "known"


def test_anki_apkg_export(tmp_path: Path) -> None:
    import base64
    import sqlite3
    import zipfile

    client, _ = make_test_client(tmp_path / "data")
    with client:
        look = client.post("/api/v1/lookup", json={"lang": "ja", "cueText": "猫が好き", "tokenIndex": 0, "helpLang": "en"}).json()
        wav = base64.b64encode(b"RIFF" + b"\0" * 100).decode()
        c = client.post("/api/v1/cards", json={"template": "sentence", "sentence": "猫が好き", "translation": "I like cats",
                                               "lemmaId": look["token"]["lemmaId"], "audioBase64": wav, "audioMime": "audio/wav",
                                               "media": {"mediaId": "m1", "source": "local", "title": "Show"}, "startMs": 1000, "endMs": 2000})
        assert c.status_code == 200, c.text
        r = client.post("/api/v1/export/anki.apkg", json={})
        assert r.status_code == 200
        apkg = tmp_path / "x.apkg"
        apkg.write_bytes(r.content)
        with zipfile.ZipFile(apkg) as z:
            names = z.namelist()
            assert "collection.anki2" in names and "media" in names and "0" in names
            z.extract("collection.anki2", tmp_path)
        flds = sqlite3.connect(tmp_path / "collection.anki2").execute("SELECT flds FROM notes").fetchall()
        assert len(flds) == 1 and "猫が好き" in flds[0][0] and "[sound:lla_" in flds[0][0]


def test_whisper_aligner_uses_asr_segments() -> None:
    import numpy as np

    from app.ai import runtime
    from app.contracts import Cue
    from app.plugins.ai import _WhisperAligner

    # speech really at 5-7 s and 10-12 s; cues say 3-5 s and 8-10 s → subtitles are 2 s early
    runtime.set_override("asr", lambda *a, **k: {"language": "en", "segments": [{"start": 5.0, "end": 7.0}, {"start": 10.0, "end": 12.0}]})
    try:
        cues = [Cue(id="a", startMs=3000, endMs=5000, text="x"), Cue(id="b", startMs=8000, endMs=10000, text="y")]
        res = _WhisperAligner().align(cues, np.zeros(16000 * 14, dtype=np.int16), 16000)
        assert res is not None and abs(res.offset_ms - 2000) <= 50
    finally:
        runtime.set_override("asr", None)
