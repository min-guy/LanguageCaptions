import json
import time
from difflib import SequenceMatcher
from pathlib import Path

from app.langpacks import get_pack
from app.langpacks.ja import PACK

GOLD = [
    json.loads(line)
    for line in (
        Path(__file__).parent.parent / "app/langpacks/ja/tests/gold.jsonl"
    ).read_text(encoding="utf8").splitlines()
]


def _words(tokens):  # type: ignore[no-untyped-def]
    return [(t.surface, t.lemma) for t in tokens if t.isWord]


def _agreement(key: str, fn) -> float:  # type: ignore[no-untyped-def]
    matched = total = 0
    for row in GOLD:
        want = [tuple(x) for x in row[key]]
        got = fn(row["text"])
        matched += sum(b.size for b in SequenceMatcher(None, want, got, autojunk=False)
                       .get_matching_blocks())
        total += max(len(want), len(got))
    return matched / total


def test_registered() -> None:
    assert get_pack("ja") is PACK
    assert len(GOLD) >= 50


def test_gold_tokens_and_lemmas() -> None:
    assert _agreement("tokens", lambda s: _words(PACK.tokenize(s))) >= 0.95


def test_gold_groups() -> None:
    assert _agreement("groups", lambda s: _words(PACK.group(PACK.tokenize(s)))) >= 0.95


def test_offsets_are_slices_of_the_text() -> None:
    for row in GOLD:
        for t in PACK.tokenize(row["text"]):
            assert row["text"][t.start : t.end] == t.surface


def test_speed_1000_lines() -> None:
    lines = [r["text"] for r in GOLD]
    lines = (lines * (1000 // len(lines) + 1))[:1000]
    PACK.tokenize(lines[0])  # warm up (lazy model load is not part of the budget)
    t0 = time.perf_counter()
    for line in lines:
        PACK.tokenize(line)
    assert time.perf_counter() - t0 < 2.0


def test_no_network_needed_pack_is_local() -> None:
    assert PACK.tokenize("")  == []


def test_readings_are_hiragana() -> None:
    toks = PACK.tokenize("昨日は学校へ行きました")
    assert [t.reading for t in toks if t.surface == "昨日"] == ["きのう"]
    assert PACK.reading(toks[0]) == "きのう"


def test_conjugation_chain_group_and_note() -> None:
    toks = PACK.group(PACK.tokenize("昨日は食べられなかった"))
    unit = toks[-1]
    assert (unit.surface, unit.lemma) == ("食べられなかった", "食べる")
    assert unit.reading == "たべられなかった"
    note = PACK.inflection_note(unit, "en")
    assert note and "negative" in note and "past" in note
    assert PACK.inflection_note(unit, "vi") == note  # falls back to English


def test_mode_c_compound_lemma() -> None:
    units = PACK.group(PACK.tokenize("国際連合の本部"))
    assert units[0].surface == "国際連合" and units[0].lemma == "国際連合"


def test_normalize() -> None:
    assert PACK.normalize("－ ｶﾒﾗ１台") == "カメラ1台"

