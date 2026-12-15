"""Line-by-line translation with context: Gemini (with local fallback) and local llama.cpp models."""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_media_library import _wait_job

from app.ai import runtime, translators
from app.api.common import make_test_client
from app.contracts import Cue, SubtitleTrack
from app.subtitles.store import with_translations
from app.subtitles.translate import BY_LINE

SRT_KO = "".join(
    f"{i + 1}\n00:00:{i * 2:02d},000 --> 00:00:{i * 2 + 1:02d},500\n{t}\n\n"
    for i, t in enumerate(["비개라는 사람인데", "감사원을 총괄하는 담당이야", "우리 편이지", "그럼 진작에 말해줬어야죠", "물은 적 없잖아"]))


def test_prompt_and_numbered_reply() -> None:
    p = translators.prompt(["우리 편이지", "그럼 진작에 말해줬어야죠"], "ko", "en",
                           before=[("비개라는 사람인데", "He's called Bigae")], after=["물은 적 없잖아"], title="Joy of Life")
    assert "Title: Joy of Life" in p and "=>  He's called Bigae" in p and "- 물은 적 없잖아" in p
    assert p.endswith("1. 우리 편이지\n2. 그럼 진작에 말해줬어야죠")
    assert translators.parse_numbered("1. He's on our side.\n2) You should've said so.", 2) == [
        "He's on our side.", "You should've said so."]
    assert translators.parse_numbered("Sure!\n2. Only two", 2) == [None, "Only two"]


@pytest.fixture
def engine_with_track(tmp_path: Path) -> Iterator[tuple[Any, Any, str]]:
    client, app = make_test_client(tmp_path / "data")
    with client:
        client.put("/api/v1/settings", json={"helpLang": "en", "targetLangs": ["ko"], "user": {"autoTranslate": False}})
        app.state.engine.db.execute("INSERT INTO media(id, source, title, episode, lang) VALUES (?,?,?,?,?)",
                                    ("m1", "local", "Joy of Life", "E01", "ko"))
        from app.subtitles.sessions import ingest_and_store

        ingest_and_store(app.state.engine, "m1", {"format": "srt", "lang": "ko", "kind": "human", "body": SRT_KO}, "ko1")
        yield client, app, "m1"
    for r in ("mt_lines", "gemini", "mt"):
        runtime.set_override(r, None)


def _translate(client: Any, media_id: str) -> dict[str, Any]:
    j = client.post(f"/api/v1/media/{media_id}/translate", json={"tgt": "en", "force": True}).json()
    done = _wait_job(client, j["jobId"])
    assert done["status"] == "done", done
    return done


def _mt_track(client: Any, media_id: str) -> dict[str, Any]:
    detail = client.get(f"/api/v1/media/{media_id}").json()
    return next(t for t in detail["tracks"] if t["kind"] == "mt")


def test_local_model_translates_each_line_with_context(engine_with_track: Any) -> None:
    client, _, mid = engine_with_track
    calls: list[dict[str, Any]] = []

    def lines(chunk: list[str], src: str, tgt: str, **kw: Any) -> list[str]:
        calls.append({"chunk": chunk, **kw})
        return [f"EN:{t}" for t in chunk]
    runtime.set_override("mt_lines", lines)
    _translate(client, mid)
    assert calls[0]["chunk"][3] == "그럼 진작에 말해줬어야죠"  # one entry per cue, nothing merged
    assert calls[0]["title"] == "Joy of Life · E01"
    track = _mt_track(client, mid)
    assert track["label"].startswith(BY_LINE)
    assert [c["text"] for c in track["cues"]][3] == "EN:그럼 진작에 말해줬어야죠"


def test_by_line_tracks_are_shown_line_by_line() -> None:
    ko = SubtitleTrack(id="ko", lang="ko", kind="human", cues=[
        Cue(id="a", startMs=0, endMs=1000, text="비개라는 사람인데"), Cue(id="b", startMs=1100, endMs=2000, text="우리 편이지")])
    mt = SubtitleTrack(id="en", lang="en", kind="mt", label=f"{BY_LINE} · Gemini", cues=[
        Cue(id="x", startMs=0, endMs=1000, text="He's called Bigae,"), Cue(id="y", startMs=1100, endMs=2000, text="he's on our side.")])
    assert [c.translation for c in with_translations([ko, mt], "en")[0].cues or []] == [
        "He's called Bigae,", "he's on our side."]


def test_gemini_used_when_chosen_and_falls_back_to_local(engine_with_track: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, app, mid = engine_with_track
    monkeypatch.setenv("LLA_GEMINI_KEY", "test-key")
    client.put("/api/v1/settings", json={"user": {"translation": {"provider": "gemini"}}})
    runtime.set_override("mt_lines", lambda chunk, src, tgt, **kw: [f"local:{t}" for t in chunk])
    runtime.set_override("gemini", lambda chunk, src, tgt, **kw: [f"gem:{t}" for t in chunk])
    done = _translate(client, mid)
    assert done["result"]["provider"] == "gemini"
    assert _mt_track(client, mid)["cues"][0]["text"] == "gem:비개라는 사람인데"

    def limited(chunk: list[str], src: str, tgt: str, **kw: Any) -> list[str]:
        raise translators.TranslatorError("Gemini error 429: quota")
    runtime.set_override("gemini", limited)
    app.state.engine.db.execute("DELETE FROM ai_cache")  # same lines: the earlier answer would be reused
    done = _translate(client, mid)
    assert done["result"]["fallbackWindows"] == 1 and "429" in done["result"]["errors"][0]
    assert _mt_track(client, mid)["cues"][0]["text"] == "local:비개라는 사람인데"


def test_gemini_request_and_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake(self: Any, method: str, url: str, **kw: Any) -> httpx.Response:
        seen.update(url=url, headers=kw["headers"], body=kw["json"])
        text = json.dumps(["He's on our side.", "You should have told me."])
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})
    from app.net import NetGateway

    monkeypatch.setattr(NetGateway, "request", fake)
    out = translators.gemini_window(["우리 편이지", "그럼 진작에 말해줬어야죠"], "ko", "en", before=[], after=[], title=None,
                                    key="k1")
    assert out == ["He's on our side.", "You should have told me."]
    assert seen["headers"]["x-goog-api-key"] == "k1" and "k1" not in seen["url"]
    assert seen["body"]["generationConfig"]["responseSchema"]["minItems"] == 2

    monkeypatch.setattr(NetGateway, "request", lambda self, m, u, **kw: httpx.Response(
        200, json={"candidates": [{"content": {"parts": [{"text": '["only one"]'}]}}]}))
    with pytest.raises(translators.TranslatorError, match="1 lines for 2"):
        translators.gemini_window(["a", "b"], "ko", "en", before=[], after=[], title=None, key="k1")


def test_gemini_key_is_stored_privately_and_never_returned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLA_GEMINI_KEY", raising=False)
    client, _ = make_test_client(tmp_path / "data")
    with client:
        assert client.get("/api/v1/translation").json()["hasGeminiKey"] is False
        r = client.put("/api/v1/translation/gemini-key", json={"key": " secret-123 "}).json()
        assert r["hasGeminiKey"] is True and "secret-123" not in json.dumps(r)
        f = translators._key_file()
        assert f.read_text() == "secret-123"
        if os.name == "posix":
            assert stat.S_IMODE(f.stat().st_mode) == 0o600
        assert "secret-123" not in json.dumps(client.get("/api/v1/settings").json())
        assert client.put("/api/v1/translation/gemini-key", json={"key": ""}).json()["hasGeminiKey"] is False
        assert not f.exists()


def test_gemini_busy_model_moves_to_a_backup(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.net import NetGateway

    asked: list[str] = []

    def fake(self: Any, method: str, url: str, **kw: Any) -> httpx.Response:
        model = url.split("/models/")[1].split(":")[0]
        asked.append(model)
        if model == "gemini-flash-lite-latest":
            return httpx.Response(503, json={"error": {"message": "This model is currently experiencing high demand."}})
        if model == "gemini-3.5-flash-lite":
            return httpx.Response(404, json={"error": {"message": "not found"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '["Hello"]'}]}}]})

    monkeypatch.setattr(NetGateway, "request", fake)
    monkeypatch.setattr(translators, "_sleep", lambda s: None)
    out, used = translators.gemini_call(["안녕"], "ko", "en", before=[], after=[], title=None, key="k",
                                        model="gemini-flash-lite-latest")
    assert (out, used) == (["Hello"], "gemini-3.1-flash-lite")
    assert asked == ["gemini-flash-lite-latest", "gemini-flash-lite-latest", "gemini-3.5-flash-lite",
                     "gemini-3.1-flash-lite"]

    monkeypatch.setattr(NetGateway, "request", lambda self, m, u, **kw: httpx.Response(
        400, json={"error": {"message": "API key not valid"}}))
    with pytest.raises(translators.TranslatorError, match="400"):
        translators.gemini_call(["a"], "ko", "en", before=[], after=[], title=None, key="k")
