import difflib
import json
import time
from pathlib import Path

from app.contracts import Token
from app.langpacks import LanguagePack
from app.langpacks.de import PACK

GOLD = Path(__file__).resolve().parents[1] / "app/langpacks/de/tests/gold.jsonl"


def _gold() -> list[dict]:  # type: ignore[type-arg]
    return [json.loads(x) for x in GOLD.read_text(encoding="utf-8").splitlines() if x.strip()]


def _words(text: str) -> list[Token]:
    return [t for t in PACK.group(PACK.tokenize(text)) if t.isWord]


def test_protocol_and_gold_size() -> None:
    assert isinstance(PACK, LanguagePack)
    assert len(_gold()) >= 50


def test_gold_agreement() -> None:
    rows = _gold()
    results = PACK.tokenize_many([r["text"] for r in rows])
    total = tok_ok = lem_ok = 0
    for r, toks in zip(rows, results, strict=True):
        exp = [tuple(t) for t in r["tokens"]]
        got = [(t.surface, t.lemma) for t in PACK.group(toks) if t.isWord]
        sm = difflib.SequenceMatcher(None, [e[0] for e in exp], [g[0] for g in got], autojunk=False)
        total += len(exp)
        for blk in sm.get_matching_blocks():
            for k in range(blk.size):
                tok_ok += 1
                lem_ok += exp[blk.a + k][1] == got[blk.b + k][1]
    assert tok_ok / total >= 0.95, tok_ok / total
    assert lem_ok / total >= 0.95, lem_ok / total


def test_separable_verb_grouping() -> None:
    words = _words("Ich rufe dich morgen an.")
    unit = [t for t in words if t.lemma == "anrufen"]
    assert [t.surface for t in unit] == ["rufe", "an"]
    assert "separable verb" in (PACK.inflection_note(unit[0], "en") or "")
    # tokens keep their own spans (not adjacent)
    assert unit[0].end < unit[1].start


def test_no_group_without_particle() -> None:
    assert [t.lemma for t in _words("Wir gehen nach Hause.")][1] == "gehen"


def test_gender_article_and_compound() -> None:
    nouns = {t.surface: t for t in _words("Die Handynummer steht auf dem Küchentisch.")}
    assert PACK.reading(nouns["Küchentisch"]) == "der"
    assert PACK.reading(nouns["Handynummer"]) == "die"
    note = PACK.inflection_note(nouns["Handynummer"], "en") or ""
    assert "Handy" in note and "compound" in note


def test_offsets_and_normalize() -> None:
    text = "- Wo ist der Bahnhof?"
    for t in PACK.tokenize(text):
        assert text[t.start : t.end] == t.surface
    assert PACK.normalize("Bär") == "Bär"
    assert PACK.tokenize("") == []


def test_speed_1000_lines() -> None:
    lines = ([r["text"] for r in _gold()] * 20)[:1000]
    PACK.tokenize_many(lines[:5])  # warm-up
    best = min(_timed(lines) for _ in range(3))
    assert best < 2.0, best


def _timed(lines: list[str]) -> float:
    t0 = time.perf_counter()
    PACK.tokenize_many(lines)
    return time.perf_counter() - t0
