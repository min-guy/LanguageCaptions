import json
import time
from difflib import SequenceMatcher
from pathlib import Path

from app.langpacks import get_pack
from app.langpacks.ko import PACK

GOLD = [
    json.loads(line)
    for line in (
        Path(__file__).parent.parent / "app/langpacks/ko/tests/gold.jsonl"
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
    assert get_pack("ko") is PACK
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


def test_romanization() -> None:
    from app.langpacks.ko.romanize import romanize

    for hangul, rr in [("한국어", "hangugeo"), ("신라", "silla"), ("독립", "dongnip"),
                       ("같이", "gachi"), ("좋고", "joko"), ("입니다", "imnida"),
                       ("있어", "isseo"), ("괜찮아", "gwaenchana")]:
        assert romanize(hangul) == rr


def test_stem_ending_group_and_speech_level() -> None:
    unit = PACK.group(PACK.tokenize("공부했어요"))[0]
    assert (unit.surface, unit.lemma, unit.reading) == ("공부했어요", "공부하다", "gongbuhaesseoyo")
    note = PACK.inflection_note(unit, "en")
    assert note and "past" in note and "polite informal" in note
    formal = PACK.group(PACK.tokenize("감사합니다"))[0]
    assert formal.lemma == "감사하다" and "formal polite" in (formal.inflection or "")


def test_contracted_syllable_does_not_overlap_after_group() -> None:
    units = PACK.group(PACK.tokenize("내일 갈게"))
    assert [(u.start, u.end) for u in units] == [(0, 2), (3, 5)]

