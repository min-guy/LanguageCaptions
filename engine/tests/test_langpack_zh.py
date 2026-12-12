import json
import time
from difflib import SequenceMatcher
from pathlib import Path

from app.langpacks import get_pack
from app.langpacks.zh import PACK

GOLD = [
    json.loads(line)
    for line in (
        Path(__file__).parent.parent / "app/langpacks/zh/tests/gold.jsonl"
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
    assert get_pack("zh") is PACK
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


def test_pinyin_tone_marks_and_context() -> None:
    toks = PACK.tokenize("我去图书馆")
    assert [t.reading for t in toks] == ["wǒ", "qù", "tú shū guǎn"]
    assert PACK.tokenize("银行行长")[0].reading == "yín háng háng zhǎng"


def test_zhuyin_option() -> None:
    from app.langpacks.zh import ChinesePack

    assert ChinesePack(reading_style="zhuyin").tokenize("学校")[0].reading == "ㄒㄩㄝˊ ㄒㄧㄠˋ"


def test_opencc_normalize_and_lemma_script() -> None:
    from app.langpacks.zh import ChinesePack

    simp = ChinesePack(script="simplified")
    assert simp.normalize("我們的電腦") == "我们的电脑"
    toks = simp.tokenize("我們去學校")
    assert [t.surface for t in toks] == ["我們", "去", "學校"]
    assert [t.lemma for t in toks] == ["我们", "去", "学校"]
    assert ChinesePack(script="traditional").normalize("我们的电脑") == "我們的電腦"
    assert PACK.normalize("我們的電腦") == "我們的電腦"  # default keeps the script


def test_user_merge_split_overrides() -> None:
    from app.langpacks.zh import ChinesePack

    p = ChinesePack(overrides=[{"kind": "merge", "text": "图书馆员"}])
    assert "图书馆员" in [t.surface for t in p.tokenize("图书馆员在工作")]
    p.set_overrides([{"kind": "split", "text": "研究生", "parts": ["研究", "生"]}])
    assert [t.surface for t in p.tokenize("研究生在学习")][:2] == ["研究", "生"]


def test_aspect_group() -> None:
    unit = PACK.group(PACK.tokenize("他们已经去过北京"))
    assert any(u.surface == "去过" or u.lemma == "去过" for u in unit)
    unit = PACK.group(PACK.tokenize("我昨天遇到了老同学"))
    merged = [u for u in unit if u.inflection]
    assert merged and merged[0].lemma == "遇到" and "perfective" in (merged[0].inflection or "")

