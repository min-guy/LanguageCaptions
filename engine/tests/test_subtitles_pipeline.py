from pathlib import Path

import numpy as np

from app.contracts import Cue, SubtitleTrack
from app.subtitles.align import align_translation, apply_offset
from app.subtitles.autosync import (
    SyncResult,
    autosync,
    autosync_from_pcm,
    energy_vad,
    register_whisper_aligner,
)
from app.subtitles.clean import clean_cues
from app.subtitles.langdetect import detect_language
from app.subtitles.service import SubtitleService

FIX = Path(__file__).resolve().parents[2] / "fixtures"


def cue(i: int, s: int, e: int, text: str = "x") -> Cue:
    return Cue(id=f"c{i}", startMs=s, endMs=e, text=text)


# ----------------------------------------------------------------- clean


def test_clean_lines() -> None:
    cues = [
        cue(1, 0, 1000, "[Music]"),
        cue(2, 1000, 2000, "♪ la la la ♪"),
        cue(3, 2000, 3000, "JOHN: Hello there (laughs)"),
        cue(4, 3000, 4000, "- Yes\n- No"),
        cue(5, 4000, 5000, "田中：おはよう"),
    ]
    out = clean_cues(cues)
    assert [c.text for c in out] == ["Hello there", "Yes\nNo", "おはよう"]


def test_rollup_fixture() -> None:
    from app.subtitles.parsers import parse_vtt

    res = parse_vtt((FIX / "subtitles/rollup.vtt").read_text(encoding="utf-8"))
    out = clean_cues(res.cues, res.word_text)
    assert [c.text for c in out] == [
        "good morning everyone",
        "today we are going to talk about",
        "how to learn a language with video",
        "it is easier than you think",
        "let us start with the first example",
    ]
    assert out[0].endMs == 3010  # merged duplicate


def test_zero_length_fixed() -> None:
    out = clean_cues([cue(1, 1000, 1000, "a"), cue(2, 1400, 2000, "b")])
    assert out[0].endMs == 1400


# ----------------------------------------------------------------- language


def test_detect_language_fixtures() -> None:
    from app.subtitles.parsers import parse_subtitles

    for lang in ["ja", "ko", "zh", "vi", "de", "ru"]:
        p = next((FIX / "episodes" / lang).glob("subtitle.*"))
        cues = parse_subtitles(p.read_text(encoding="utf-8"), None).cues
        assert detect_language(cues)[0] == lang, lang
    assert detect_language([cue(1, 0, 1, "Hello my friend, how are you doing today?")])[0] == "en"


# ----------------------------------------------------------------- alignment


def test_align_translation() -> None:
    tgt = [cue(1, 1000, 3000, "a"), cue(2, 3500, 5000, "b"), cue(3, 6000, 7000, "c")]
    tr = [
        cue(1, 1100, 2900, "A1"),
        cue(2, 3400, 4000, "B1"),
        cue(3, 4000, 5100, "B2"),
        cue(4, 20000, 21000, "orphan"),
    ]
    out = align_translation(tgt, tr)
    assert [c.translation for c in out] == ["A1", "B1\nB2", None]
    assert tgt[0].translation is None  # inputs untouched


def test_align_ep_fixtures_self() -> None:
    from app.subtitles.parsers import parse_subtitles

    cues = parse_subtitles((FIX / "episodes/de/subtitle.srt").read_text(encoding="utf-8"), None).cues
    shifted = apply_offset(cues, 150)
    out = align_translation(cues, [c.model_copy(update={"text": "T" + c.id}) for c in shifted])
    assert all(c.translation == "T" + c.id for c in out)


def test_offset_clamps_and_shifts_words() -> None:
    from app.contracts import WordTiming

    c = cue(1, 100, 500).model_copy(update={"words": [WordTiming(startMs=100, endMs=200, i=0)]})
    o = apply_offset([c], -300)[0]
    assert (o.startMs, o.endMs, o.words[0].startMs) == (0, 200, 0)  # type: ignore[index]
    assert apply_offset([c], 1000)[0].startMs == 1100


# ----------------------------------------------------------------- autosync

SR = 16000


def _speech(cues: list[Cue], seconds: int, shift_ms: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    pcm = rng.normal(0, 0.003, seconds * SR).astype(np.float32)
    for c in cues:
        a, b = (c.startMs + shift_ms) * SR // 1000, (c.endMs + shift_ms) * SR // 1000
        n = np.arange(b - a)
        pcm[a:b] += (0.3 * np.sin(2 * np.pi * 220 * n / SR) * rng.uniform(0.6, 1)).astype(
            np.float32
        )
    return pcm


def _random_cues(seed: int = 1, n: int = 40) -> list[Cue]:
    rng = np.random.default_rng(seed)
    t, out = 3000, []
    for i in range(n):
        d = int(rng.integers(900, 3500))
        out.append(cue(i, t, t + d))
        t += d + int(rng.integers(400, 2500))
    return out


def test_vad_basic() -> None:
    pcm = _speech([cue(1, 1000, 2000)], 4, 0)
    v = energy_vad(pcm, SR)
    assert v[150:190].mean() > 0.95 and v[:80].mean() < 0.05 and v[260:].mean() < 0.05


def test_autosync_recovers_known_offsets() -> None:
    cues = _random_cues()
    secs = cues[-1].endMs // 1000 + 30
    for shift in (2340, -1800, 0, 12_500):
        pcm = _speech(cues, secs, shift)
        res = autosync_from_pcm(cues, pcm, SR)
        assert abs(res.offset_ms - shift) <= 30, (shift, res)
        assert res.confidence > 0.3


def test_autosync_int16_and_response() -> None:
    cues = _random_cues(3)
    pcm = (_speech(cues, cues[-1].endMs // 1000 + 10, 700) * 32767).astype(np.int16)
    r = autosync("t1", cues, pcm, SR)
    assert r.trackId == "t1" and r.offsetMs is not None and abs(r.offsetMs - 700) <= 30


def test_autosync_silence_has_zero_confidence() -> None:
    r = autosync_from_pcm(_random_cues(), np.zeros(SR * 100, dtype=np.float32), SR)
    assert r.confidence == 0.0


def test_whisper_hook() -> None:
    class Fake:
        def align(self, cues, pcm, sample_rate):  # type: ignore[no-untyped-def]
            return SyncResult(123, 0.9)

    try:
        import pytest

        register_whisper_aligner(None)  # the AI plugin installs one when an app is created
        with pytest.raises(ValueError):
            autosync("t", [], np.zeros(10), SR, "whisper")
        register_whisper_aligner(Fake())
        assert autosync("t", [], np.zeros(10), SR, "whisper").offsetMs == 123
    finally:
        register_whisper_aligner(None)


# ----------------------------------------------------------------- service


def test_service_ingest_all_fixture_languages() -> None:
    svc = SubtitleService()
    for lang, name in [("ja", "srt"), ("ko", "vtt"), ("zh", "ass"), ("vi", "json3"),
                       ("de", "srt"), ("ru", "vtt")]:
        body = (FIX / f"episodes/{lang}/subtitle.{name}").read_text(encoding="utf-8")
        t = svc.ingest({"format": name, "kind": "human", "body": body}, track_id="T")
        assert isinstance(t, SubtitleTrack)
        assert t.lang == lang
        assert t.cues and all(c.tokens for c in t.cues)
        assert t.cues[0].id.startswith("T-c")


def test_service_word_timings_remapped_to_tokens() -> None:
    body = (FIX / "subtitles/sample.json3").read_text(encoding="utf-8")
    t = SubtitleService().ingest({"format": "json3", "kind": "auto", "lang": "de", "body": body})
    c = t.cues[0]  # type: ignore[index]
    assert c.words and [w.i for w in c.words] == [0, 1, 2]
    assert c.tokens and c.tokens[c.words[1].i].surface.startswith("Morgen")


def test_service_rollup_end_to_end() -> None:
    body = (FIX / "subtitles/rollup.vtt").read_text(encoding="utf-8")
    t = SubtitleService().ingest({"format": "vtt", "kind": "auto", "body": body})
    assert t.lang == "en" and len(t.cues or []) == 5
    c = t.cues[1]  # type: ignore[index]
    assert c.words and c.tokens and c.tokens[c.words[-1].i].surface == "about"


def test_service_align_and_offset() -> None:
    svc = SubtitleService()
    de = svc.ingest({"format": "srt", "kind": "human",
                     "body": (FIX / "subtitles/sample.srt").read_text(encoding="utf-8")})
    en = SubtitleTrack(id="en", lang="en", kind="mt", cues=[
        cue(1, 1000, 4000, "Good morning, Anna!")])
    out = svc.align_translation(de, en)
    assert out.cues[0].translation == "Good morning, Anna!"  # type: ignore[index]
    assert svc.apply_offset(out, 500).cues[0].startMs == 1500  # type: ignore[index]
