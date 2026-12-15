import sqlite3
from pathlib import Path

from dictpipe.fixture import build_fixture_db
from dictpipe.norm import reading_norm
from dictpipe.parsers import parse_cedict, parse_jmdict, pinyin_marks

FX = Path(__file__).parent / "fixtures"


def test_pinyin_marks():
    assert pinyin_marks("Zhong1 guo2") == "Zhōng guó"
    assert pinyin_marks("lu:4") == "lǜ"
    assert pinyin_marks("hao3") == "hǎo"
    assert pinyin_marks("liu2") == "liú"


def test_reading_norm():
    assert reading_norm("zh", "zhōng guó") == reading_norm("zh", "zhong1 guo2") == "zhong1guo2"
    assert reading_norm("ja", "タベル") == "たべる"


def test_jmdict_multilang():
    es = {e.headword: e for e in parse_jmdict(FX / "jmdict_sample.xml")}
    eat = es["食べる"]
    assert ("de", "essen") in eat.senses and ("ru", "есть") in eat.senses
    assert eat.pos == "Ichidan verb" and eat.common
    assert es["今日"].readings == ["きょう", "こんにち"]
    assert es["私"].forms == ["わたし"]


def test_cedict_forms():
    e = {x.headword: x for x in parse_cedict(FX / "cedict_sample.u8")}["中国"]
    assert e.forms == ["中國"] and e.reading == "Zhōng guó"


def test_build_deterministic_and_content(tmp_path):
    a = build_fixture_db(tmp_path / "a.db")
    b = build_fixture_db(tmp_path / "b.db")
    dump = lambda p: list(sqlite3.connect(p).iterdump())
    assert dump(a) == dump(b)
    db = sqlite3.connect(a)
    langs = dict(db.execute("SELECT lang, COUNT(*) FROM dict_entry GROUP BY lang"))
    assert langs["ja"] >= 7 and langs["zh"] >= 6 and langs["ko"] == 5 and langs["ru"] == 1
    # senseless / same-language / unsupported entries are dropped
    assert db.execute("SELECT COUNT(*) FROM dict_entry WHERE headword IN ('空','xyz','Haus')"
                      ).fetchone()[0] == 0
    # frequency rank applied (also through alternate forms)
    assert db.execute("SELECT freq_rank FROM dict_entry WHERE headword='食べる'").fetchone()[0] == 2
    assert db.execute("SELECT freq_rank FROM dict_entry WHERE headword='中国' AND src='cedict'"
                      ).fetchone()[0] == 3
    assert db.execute("SELECT COUNT(*) FROM dict_fts WHERE dict_fts MATCH 'Katze'").fetchone()[0] == 1
    assert "ja->de" in db.execute("SELECT value FROM dict_meta WHERE key='coverage'").fetchone()[0]


def test_pitch_accent(tmp_path):
    from dictpipe.build import add_pitch
    from dictpipe.parsers import parse_pitch

    rows = {(h, r): a for h, r, a in parse_pitch(FX / "pitch_ja.txt")}
    assert rows[("食べる", "たべる")] == "2" and rows[("あ", "あ")] == "1"  # kana word: reading = headword
    db = sqlite3.connect(build_fixture_db(tmp_path / "d.db"))
    assert db.execute("SELECT accents FROM dict_pitch WHERE headword='日本' AND reading='にほん'").fetchone() == ("2",)
    # an existing dict.db without the table gets it in place (dictpipe add-pitch)
    old = sqlite3.connect(tmp_path / "old.db")
    assert add_pitch(old, [("x", "y", "0,3")]) == 1
    assert old.execute("SELECT accents FROM dict_pitch").fetchone() == ("0,3",)


def test_pitch_positions_from_mixed_field(tmp_path):
    from dictpipe.parsers import parse_pitch

    f = tmp_path / "a.txt"
    f.write_text("一応\tいちおう\t(副)0,(名)0\n挙句\tあげく\t(副)0,(名)0,1\nbad line\n", encoding="utf-8")
    assert list(parse_pitch(f)) == [("一応", "いちおう", "0"), ("挙句", "あげく", "0,1")]
