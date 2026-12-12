import time

import pytest
from test_dictionary_support import build_fixture, pipeline_module

from app.dictionary import DictionaryService
from app.dictionary import normalize as eng_norm


@pytest.fixture(scope="module")
def svc(tmp_path_factory):
    return DictionaryService(build_fixture(tmp_path_factory.mktemp("dict") / "dict.db"))


def test_norm_parity_with_pipeline():
    pn = pipeline_module("norm")
    samples = [("zh", "Zhōng guó"), ("zh", "zhong1 guo2"), ("zh", "lǜ"), ("zh", "nu:3"),
               ("zh", "ma5"), ("ja", "タベル"), ("ja", "た・べる"), ("ko", "먹다"), ("vi", "Đẹp")]
    for lang, r in samples:
        assert pn.reading_norm(lang, r) == eng_norm.reading_norm(lang, r)
    assert pn.key_norm("ＡＢＣ") == eng_norm.key_norm("ＡＢＣ")


def test_step1_direct_bilingual_help_langs(svc):
    for help_lang, gloss in [("en", "to eat"), ("de", "essen"), ("ru", "есть")]:
        hit = svc.lookup("ja", "食べる", help_lang)
        assert hit.source_chain == ["dict"], help_lang
        assert hit.entries[0].senses[0].gloss == gloss
        assert hit.entries[0].senses[0].source == "jmdict"
        assert hit.entries[0].reading == "たべる" and hit.entries[0].freqRank == 2


def test_reading_matching_and_alt_forms(svc):
    assert svc.lookup("ja", "今日", "en", reading="こんにち").entries[0].lemma == "今日"
    assert svc.lookup("ja", "わたし", "en").entries[0].lemma == "私"   # alternate written form
    assert svc.lookup("ja", "タベル", "en").entries[0].lemma == "食べる"  # reading-only (katakana)
    assert svc.lookup("ja", "ねこ", "en").entries[0].lemma == "猫"
    # simplified, traditional and tone-agnostic pinyin
    assert svc.lookup("zh", "中國", "en").entries[0].lemma == "中国"
    assert svc.lookup("zh", "绿", "en", reading="lǜ").entries[0].reading == "lǜ"
    assert svc.lookup("zh", "吃", "de").entries[0].senses[0].gloss == "essen"
    assert svc.lookup("zh", "吃", "en", reading="chī").found


def test_step2_wiktionary_and_fallback(svc):
    hit = svc.lookup("ko", "먹다", "en")
    assert hit.source_chain == ["wiktionary"]
    assert hit.entries[0].senses[0].source == "wikt:en"
    hit = svc.lookup("ko", "먹다", "de")
    assert hit.source_chain == ["wiktionary"] and hit.entries[0].senses[0].gloss == "essen"
    assert svc.lookup("vi", "đẹp", "de").entries[0].senses[0].gloss == "schön"
    assert svc.lookup("ru", "дом", "de").entries[0].senses[0].gloss == "Haus"


def test_step1_beats_step2_and_pivot(svc):
    hit = svc.lookup("ja", "猫", "de")  # no jmdict German gloss -> Wiktionary (de edition)
    assert hit.source_chain == ["wiktionary"] and hit.entries[0].senses[0].gloss == "Katze"
    hit = svc.lookup("ko", "사랑", "ru")  # nothing in ru: English handed to the LLM pivot
    assert not hit.found and hit.pivot_entries[0].senses[0].gloss == "love"
    assert not svc.lookup("ja", "ぬるぽ", "en").found


def test_fts_search(svc):
    assert any(r["headword"] == "猫" for r in svc.search("Katze", "ja"))
    assert any(r["headword"] == "食べる" for r in svc.search("to eat"))


def test_lookup_latency_and_readonly(svc):
    t = time.perf_counter()
    for _ in range(200):
        svc.lookup("ja", "食べる", "en", reading="たべる")
    assert (time.perf_counter() - t) / 200 < 0.02
    with pytest.raises(Exception, match="readonly|read-only|query_only"):
        svc._conn().execute("DELETE FROM dict_entry")


def test_missing_db_is_graceful(tmp_path):
    s = DictionaryService(tmp_path / "nope.db")
    assert not s.available and not s.lookup("ja", "猫", "en").found
