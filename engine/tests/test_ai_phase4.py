"""Phase 4 (4A–4D) with fake model implementations (real models are exercised by `download` tests)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_media_library import _wait_job

from app.ai import runtime
from app.ai.backends.asr import filter_segments, segments_to_json3
from app.api.common import make_test_client
from app.contracts import Cue, SubtitleTrack
from app.subtitles.translate import merge_sentences, split_translation, translate_track

SRT_JA = """1
00:00:00,500 --> 00:00:01,500
猫が

2
00:00:01,600 --> 00:00:02,500
好きです。

3
00:00:03,000 --> 00:00:04,000
雨です。
"""


@pytest.fixture
def fakes() -> Iterator[dict[str, list]]:
    calls: dict[str, list] = {"asr": [], "mt": [], "llm": []}

    def asr(audio: str, lang: str | None, **_: object) -> dict:
        calls["asr"].append((audio, lang))
        return {"language": lang or "ja", "segments": [
            {"start": 0.5, "end": 2.0, "text": "猫が好きです。",
             "words": [{"start": 0.5, "end": 1.0, "word": "猫が"}, {"start": 1.0, "end": 2.0, "word": "好きです。"}]},
            {"start": 2.5, "end": 4.0, "text": "雨です。", "words": []},
        ]}

    def mt(texts: list[str], src: str, tgt: str) -> list[str]:
        calls["mt"].append((texts, src, tgt))
        return [f"[{tgt}] {t}" for t in texts]

    def llm(messages: list[dict[str, str]], **_: object) -> Iterator[str]:
        calls["llm"].append(messages)
        yield from ["Meaning: ", "cat", "."]

    runtime.set_override("asr", asr)
    runtime.set_override("mt", mt)
    runtime.set_override("llm", llm)
    yield calls
    for r in ("asr", "mt", "llm"):
        runtime.set_override(r, None)


@pytest.fixture(scope="module")
def video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    d = tmp_path_factory.mktemp("ai")
    out = d / "Movie.mkv"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=5:s=160x120:r=10",
                    "-f", "lavfi", "-i", "sine=f=440:d=5", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def test_hallucination_filter() -> None:
    segs: list[dict[str, Any]] = [{"text": "Thanks for watching!"}, {"text": "こんにちは"}, {"text": "こんにちは"},
            {"text": "こんにちは"}, {"text": "  "}, {"text": "x", "compression_ratio": 3.0},
            {"text": "ok", "avg_logprob": -2.0, "no_speech_prob": 0.9}]
    assert [s["text"] for s in filter_segments(segs)] == ["こんにちは", "こんにちは"]
    j = segments_to_json3([{"start": 1.0, "end": 2.0, "text": "a b", "words": [
        {"start": 1.0, "end": 1.4, "word": "a"}, {"start": 1.5, "end": 2.0, "word": " b"}]}])
    assert j["events"][0]["segs"][1]["tOffsetMs"] == 500


def test_sentence_merge_and_split() -> None:
    cues = [Cue(id="1", startMs=0, endMs=1000, text="猫が"), Cue(id="2", startMs=1100, endMs=2000, text="好きです。"),
            Cue(id="3", startMs=5000, endMs=6000, text="雨")]
    assert merge_sentences(cues) == [[0, 1], [2]]
    assert split_translation("I really like cats a lot", [2, 5], "en") == ["I really", "like cats a lot"]
    tr = SubtitleTrack(id="t", lang="ja", kind="human", cues=cues)  # type: ignore[arg-type]
    mt = translate_track(tr, "en", lambda xs, s, t: [x.upper() for x in xs])
    assert mt.lang == "en" and len(mt.cues or []) == 3 and mt.cues[2].text == "雨"  # type: ignore[index]


def test_generate_subtitles_offline(tmp_path: Path, video: Path, fakes: dict) -> None:
    client, _ = make_test_client(tmp_path / "data")
    with client:
        client.put("/api/v1/settings", json={"offlineMode": True, "helpLang": "en", "targetLangs": ["ja"]})
        r = client.post("/api/v1/media/import", json={"path": str(video)}).json()
        _wait_job(client, r["jobId"])
        j = client.post(f"/api/v1/media/{r['mediaId']}/transcribe", json={"lang": "ja"}).json()
        job = _wait_job(client, j["jobId"])
        assert job["status"] == "done", job
        assert fakes["asr"][0][1] == "ja" and fakes["asr"][0][0].endswith(".wav")
        # the automatic pre-translation is a follow-up job: wait for it
        for tj in client.get("/api/v1/jobs").json().get("jobs", []):
            if tj.get("kind") == "translate":
                _wait_job(client, tj["id"])
        detail = client.get(f"/api/v1/media/{r['mediaId']}").json()
        wt = [t for t in detail["tracks"] if t["kind"] == "whisper"]
        assert wt and wt[0]["cues"][0]["startMs"] == 500
        # the Whisper track was pre-translated automatically into the help language
        assert any("[en]" in (c.get("translation") or "") for c in wt[0]["cues"]) or any(
            t["kind"] == "mt" for t in detail["tracks"])


def test_translate_job_and_help_language_switch(tmp_path: Path, fakes: dict) -> None:
    client, app = make_test_client(tmp_path / "data")
    with client:
        client.put("/api/v1/settings", json={"helpLang": "en", "targetLangs": ["ja"], "user": {"autoTranslate": False}})
        media_id = "m-ai"
        app.state.engine.db.execute("INSERT INTO media(id, source, title, lang) VALUES (?,?,?,?)",
                                 (media_id, "local", "T", "ja"))
        from app.subtitles.sessions import ingest_and_store

        ingest_and_store(app.state.engine, media_id, {"format": "srt", "lang": "ja", "kind": "human", "body": SRT_JA}, "ja1")
        assert not fakes["mt"]
        for tgt in ("en", "de"):
            j = client.post(f"/api/v1/media/{media_id}/translate", json={"tgt": tgt}).json()
            assert _wait_job(client, j["jobId"])["status"] == "done"
        assert [c[2] for c in fakes["mt"]] == ["en", "de"]
        assert fakes["mt"][0][0][0] == "猫が好きです。"  # merged into a sentence before MT
        detail = client.get(f"/api/v1/media/{media_id}").json()
        assert {t["lang"] for t in detail["tracks"] if t["kind"] == "mt"} == {"en", "de"}


def test_explain_stream_and_ai_definitions(tmp_path: Path, fakes: dict) -> None:
    client, _ = make_test_client(tmp_path / "data")
    with client:
        r = client.post("/api/v1/explain", json={"lang": "ja", "cueText": "猫が好き", "helpLang": "en", "mode": "explain"})
        assert r.status_code == 200
        chunks = [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")]
        assert "".join(c.get("text", "") for c in chunks) == "Meaning: cat."
        assert chunks[-1]["done"] is True
        # cached: second call does not hit the LLM
        client.post("/api/v1/explain", json={"lang": "ja", "cueText": "猫が好き", "helpLang": "en", "mode": "explain"})
        assert len(fakes["llm"]) == 1
        ask = client.post("/api/v1/explain", json={"lang": "ja", "cueText": "猫が好き", "helpLang": "de",
                                                   "mode": "ask", "question": "Why が?"})
        assert "Why が?" in fakes["llm"][-1][-1]["content"] and ask.status_code == 200
        # unknown word → LLM contextual definition (chain step 4)
        look = client.post("/api/v1/lookup", json={"lang": "ja", "cueText": "ぴえんぴえん", "tokenIndex": 0,
                                                    "helpLang": "en"}).json()
        if look["token"]["isWord"] and look["sourceChain"]:
            assert look["sourceChain"][-1] in ("llm", "pivot_llm", "dict", "wiktionary")


def test_explain_without_model_is_503(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def none(role: str) -> object:
        raise runtime.ModelUnavailable(role, None, "not downloaded")

    monkeypatch.setattr(runtime, "model_for", none)
    client, _ = make_test_client(tmp_path / "data")
    with client:
        r = client.post("/api/v1/explain", json={"lang": "ja", "cueText": "猫", "helpLang": "en", "mode": "explain"})
        assert r.status_code == 503


def _installed(model_id: str) -> bool:
    from app.ai.registry import get_item

    item = get_item(model_id)
    return bool(item and item.is_installed())


@pytest.mark.skipif(not (_installed("mt-nllb-600m-ct2-int8") and _installed("asr-whisper-small-int8")),
                    reason="real ASR/MT models not downloaded")
def test_real_models_in_worker(tmp_path: Path) -> None:
    from app.ai.state import select_model

    select_model("mt", "mt-nllb-600m-ct2-int8")
    select_model("asr", "asr-whisper-small-int8")
    try:
        assert runtime.translate(["猫が好きです。"], "ja", "en")[0].lower().startswith("i like cat")
        wav = tmp_path / "tone.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=10",
                        "-ar", "16000", "-ac", "1", str(wav)], check=True)
        assert runtime.transcribe(str(wav), "ja")["segments"] == []  # no hallucinated lines on a tone
    finally:
        runtime.shutdown()


def test_session_audio_in(tmp_path: Path) -> None:
    import base64

    from app.hub import audio_in

    client, _ = make_test_client(tmp_path / "data")
    with client:
        sid = client.post("/api/v1/sessions", json={"media": {"mediaId": "youtube:abc", "source": "youtube"}}).json()["sessionId"]
        pcm = (b"\x01\x00" * 8000)  # 0.5 s
        r = client.post(f"/api/v1/sessions/{sid}/audio", json={"pcm16kB64": base64.b64encode(pcm).decode(), "startWallMs": 1000})
        assert r.status_code == 200 and r.json()["bufferedSeconds"] == 0.5
        assert len(audio_in.stream(sid).pcm_between(1100, 1300)) == 2 * 3200
        assert client.post("/api/v1/sessions/nope/audio", json={"pcm16kB64": "", "startWallMs": 0}).status_code == 404


def test_gpu_falls_back_to_cpu_when_cuda_libs_missing() -> None:
    from app.ai.backend import BaseModelBackend, Placement

    class B(BaseModelBackend):
        def _load(self, spec: Any, placement: Placement) -> None:
            self.where = placement

        def _unload(self) -> None:
            pass

        def _run(self, job: Any) -> Any:
            if self.where == Placement.GPU:
                raise RuntimeError("Library libcublas.so.12 is not found or cannot be loaded")
            return "ok"

        def estimate(self, spec: Any, hw: Any) -> Any:
            raise NotImplementedError

    class Spec:
        id = "m"

    b = B()
    b.load(Spec(), Placement.GPU)  # type: ignore[arg-type]
    assert b.run({}) == "ok"
    assert b.placement == Placement.CPU
