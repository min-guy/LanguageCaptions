import difflib
import json
import time
import unicodedata
from pathlib import Path

import pytest

from app.langpacks import LanguagePack
from app.langpacks.vi import PACK, VietnamesePack, setup_vncorenlp
from app.langpacks.vi.pack import vncorenlp_available

GOLD = Path(__file__).resolve().parents[1] / "app/langpacks/vi/tests/gold.jsonl"


def _gold() -> list[dict]:  # type: ignore[type-arg]
    return [json.loads(x) for x in GOLD.read_text(encoding="utf-8").splitlines() if x.strip()]


def _agreement(pack: VietnamesePack, rows: list[dict]) -> tuple[float, float]:  # type: ignore[type-arg]
    total = tok_ok = lem_ok = 0
    for r in rows:
        exp = [tuple(t) for t in r["tokens"]]
        got = [(t.surface, t.lemma) for t in pack.tokenize(r["text"]) if t.isWord]
        sm = difflib.SequenceMatcher(None, [e[0] for e in exp], [g[0] for g in got], autojunk=False)
        total += len(exp)
        for blk in sm.get_matching_blocks():
            for k in range(blk.size):
                tok_ok += 1
                lem_ok += exp[blk.a + k][1] == got[blk.b + k][1]
    return tok_ok / total, lem_ok / total


def test_protocol_and_gold_size() -> None:
    assert isinstance(PACK, LanguagePack)
    assert len(_gold()) >= 50


@pytest.mark.skipif(not vncorenlp_available(), reason="VnCoreNLP assets not installed")
def test_gold_agreement_vncorenlp() -> None:
    pack = VietnamesePack(backend="vncorenlp")
    assert pack.backend == "vncorenlp"
    tok, lem = _agreement(pack, _gold())
    assert tok >= 0.95 and lem >= 0.95, (tok, lem)


def test_underthesea_fallback_works_and_is_reported() -> None:
    pack = VietnamesePack(backend="underthesea")
    assert pack.backend == "underthesea"
    toks = pack.tokenize("Tôi yêu Việt Nam.")
    assert toks[0].surface == "Tôi" and toks[-1].surface == "." and not toks[-1].isWord
    tok, _ = _agreement(pack, _gold())  # informational: ~80% expected (A12.5 L3)
    assert tok > 0.6


def test_missing_assets_fall_back(tmp_path: Path) -> None:
    pack = VietnamesePack(asset_path=tmp_path)
    assert pack.backend == "underthesea"
    assert pack.tokenize("Xin chào")


def test_offsets_and_normalize() -> None:
    decomposed = unicodedata.normalize("NFD", "Tôi yêu bạn")
    assert PACK.normalize(decomposed) == "Tôi yêu bạn"
    text = "- Hôm nay trời đẹp quá!"
    for t in PACK.tokenize(text):
        assert text[t.start : t.end] == t.surface
    assert PACK.tokenize("   ") == []


def test_reading_and_notes() -> None:
    t = next(x for x in PACK.tokenize("Chúng ta đi") if x.surface == "Chúng ta")
    assert PACK.reading(t) is None
    assert PACK.group([t]) == [t]
    if PACK.backend == "vncorenlp":
        assert "2 syllables" in (PACK.inflection_note(t, "en") or "")


@pytest.mark.skipif(not vncorenlp_available(), reason="VnCoreNLP assets not installed")
def test_speed_1000_lines() -> None:
    lines = [r["text"] for r in _gold()]
    lines = (lines * 20)[:1000]
    PACK.tokenize(lines[0])  # warm-up: JVM + model load
    best = min(_time(lines) for _ in range(3))
    assert best < 2.0, best


def _time(lines: list[str]) -> float:
    t0 = time.perf_counter()
    for ln in lines:
        PACK.tokenize(ln)
    return time.perf_counter() - t0


@pytest.mark.download
def test_setup_downloads_vncorenlp(tmp_path: Path) -> None:
    d = setup_vncorenlp(tmp_path / "vn")
    assert (d / "VnCoreNLP-1.2.jar").is_file()
    assert (d / "models/wordsegmenter/wordsegmenter.rdr").is_file()
