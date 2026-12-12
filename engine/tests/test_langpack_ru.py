import difflib
import json
import time
from pathlib import Path

from app.langpacks import LanguagePack
from app.langpacks.ru import PACK, RussianPack, fold_yo

GOLD = Path(__file__).resolve().parents[1] / "app/langpacks/ru/tests/gold.jsonl"


def _gold() -> list[dict]:  # type: ignore[type-arg]
    return [json.loads(x) for x in GOLD.read_text(encoding="utf-8").splitlines() if x.strip()]


def _agreement(pack: RussianPack) -> tuple[float, float]:
    rows = _gold()
    results = pack.tokenize_many([r["text"] for r in rows])
    total = tok_ok = lem_ok = 0
    for r, toks in zip(rows, results, strict=True):
        exp = [tuple(t) for t in r["tokens"]]
        got = [(t.surface, t.lemma) for t in toks if t.isWord]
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


def test_gold_agreement_with_spacy_context() -> None:
    tok, lem = _agreement(RussianPack(use_spacy=True))
    assert tok >= 0.95 and lem >= 0.95, (tok, lem)


def test_pymorphy_only_fallback_reasonable() -> None:
    tok, lem = _agreement(RussianPack(use_spacy=False))
    assert tok >= 0.95 and lem >= 0.90, (tok, lem)


def test_offsets_hyphen_punct_numbers() -> None:
    text = "- Кто-то сказал по-русски в 8:30, ёлка!"
    toks = PACK.tokenize(text)
    for t in toks:
        assert text[t.start : t.end] == t.surface
    surfaces = [t.surface for t in toks]
    assert "Кто-то" in surfaces and "по-русски" in surfaces and "8:30" in surfaces
    assert not next(t for t in toks if t.surface == "-").isWord
    assert next(t for t in toks if t.surface == "8:30").pos == "NUM"


def test_yo_and_stress_normalization() -> None:
    assert fold_yo("Ёлка пришёл") == "Елка пришел"
    assert PACK.normalize("за́мок") == "замок"
    # е written for ё still lemmatizes
    assert next(t for t in PACK.tokenize("елка") if t.isWord).lemma in ("ёлка", "елка")


def test_context_disambiguation_and_notes() -> None:
    toks = {t.surface: t for t in PACK.tokenize("Мы пошли в кино с друзьями.") if t.isWord}
    assert toks["пошли"].lemma == "пойти"
    note = PACK.inflection_note(toks["друзьями"], "en") or ""
    assert "instrumental" in note and "plural" in note
    assert "perfective" in (PACK.inflection_note(toks["пошли"], "en") or "")
    assert PACK.reading(toks["пошли"]) is None  # stress marks: TODO
    assert PACK.group([toks["пошли"]])[0] is toks["пошли"]


def test_proper_noun_lemma_capitalized() -> None:
    t = next(x for x in PACK.tokenize("Я живу в Москве.") if x.surface == "Москве")
    assert t.lemma == "Москва" and t.pos == "PROPN"


def test_speed_1000_lines() -> None:
    lines = ([r["text"] for r in _gold()] * 20)[:1000]
    PACK.tokenize_many(lines[:5])
    best = min(_timed(lines) for _ in range(3))
    assert best < 2.0, best


def _timed(lines: list[str]) -> float:
    t0 = time.perf_counter()
    PACK.tokenize_many(lines)
    return time.perf_counter() - t0
