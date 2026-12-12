import json
from pathlib import Path

import pytest

from app.subtitles.errors import MAX_CUES, MAX_TRACK_BYTES, SubtitleError
from app.subtitles.parsers import parse_subtitles, sniff_format

FIX = Path(__file__).resolve().parents[2] / "fixtures"
SUB = FIX / "subtitles"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


ALL = sorted(SUB.glob("*")) + sorted(FIX.glob("episodes/*/subtitle.*"))


@pytest.mark.parametrize("path", ALL, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_fixture_parses_and_is_markup_free(path: Path) -> None:
    res = parse_subtitles(_read(path), None)
    assert res.cues
    for c in res.cues:
        assert c.text and "<" not in c.text and "{" not in c.text
        assert c.endMs >= c.startMs >= 0
    assert [c.startMs for c in res.cues] == sorted(c.startMs for c in res.cues)


def test_sniffing() -> None:
    expect = {
        "sample.srt": "srt", "crlf-bom.srt": "srt", "sample.vtt": "vtt", "rollup.vtt": "vtt",
        "styled.ass": "ass", "sample.ttml": "ttml", "sample.json3": "json3",
        "sample.lrc": "lrc", "sample.sbv": "sbv",
    }
    for name, fmt in expect.items():
        assert sniff_format(_read(SUB / name)) == fmt, name


def test_srt_crlf_bom_and_tags() -> None:
    cues = parse_subtitles(_read(SUB / "crlf-bom.srt"), "srt").cues
    assert cues[0].text == "Hello there." and cues[0].startMs == 1000
    assert cues[1].text == "How are you?\n- Fine, thanks."
    assert cues[2].startMs == cues[2].endMs == 4100
    assert (cues[3].startMs, cues[3].endMs) == (5000, 6500)  # trailing X1:.. coords ignored


def test_vtt_ids_and_words() -> None:
    res = parse_subtitles(_read(SUB / "rollup.vtt"), "vtt")
    assert res.lang_hint == "en"
    with_words = [c for c in res.cues if c.words]
    assert with_words and with_words[0].words
    assert res.word_text[with_words[0].id][-1] == "about"


def test_ass_styling_karaoke_drawing() -> None:
    cues = parse_subtitles(_read(SUB / "styled.ass"), "ass").cues
    texts = [c.text for c in cues]
    assert "今日はいい天気ですね。\nそうですね。" in texts
    assert "Bold green line and a plain tail" in texts
    assert "Thank you\nありがとう" in texts
    assert not any("m 0 0" in t for t in texts)  # drawing dropped
    assert not any("Comment" in t for t in texts)
    kara = next(c for c in cues if c.text.startswith("散歩"))
    assert kara.words and len(kara.words) == 9 and kara.words[0].startMs == kara.startMs


def test_ttml() -> None:
    cues = parse_subtitles(_read(SUB / "sample.ttml"), "ttml").cues
    assert cues[1].text == "뭐 했어?\n그냥 집에 있었어." or "\n" in cues[1].text
    assert (cues[2].startMs, cues[2].endMs) == (4000, 6000)
    assert cues[2].text == "tick-time example"


def test_json3_words() -> None:
    res = parse_subtitles(_read(SUB / "sample.json3"), "json3")
    c = res.cues[0]
    assert c.text == "Guten Morgen zusammen"
    assert [w.startMs for w in c.words or []] == [1000, 1600, 2200]
    assert res.word_text[c.id] == ["Guten", "Morgen", "zusammen"]
    assert len(res.cues) == 3  # "\n" append event dropped


def test_lrc_and_sbv() -> None:
    lrc = parse_subtitles(_read(SUB / "sample.lrc"), "lrc").cues
    assert [c.startMs for c in lrc] == [1000, 4500, 8200]
    assert lrc[0].endMs == 4500 and lrc[2].endMs == 12000 and lrc[2].words
    sbv = parse_subtitles(_read(SUB / "sample.sbv"), "sbv").cues
    assert sbv[0].text.startswith("Xin") and sbv[1].startMs == 3500


def test_bilibili_and_srv3() -> None:
    body = json.dumps({"body": [{"from": 1.5, "to": 3.0, "content": "你好<b>吗</b>"}]})
    c = parse_subtitles(body, "other").cues
    assert (c[0].startMs, c[0].endMs, c[0].text) == (1500, 3000, "你好吗")
    srv3 = '<timedtext><body><p t="1000" d="2000"><s>a</s><s t="500"> b</s></p></body></timedtext>'
    r = parse_subtitles(srv3, "srv3")
    assert r.cues[0].text == "a b" and r.cues[0].words


def test_declared_format_overridden_by_sniffing() -> None:
    assert parse_subtitles(_read(SUB / "sample.vtt"), "srt").cues[0].text


def test_limits_and_hostile_input() -> None:
    with pytest.raises(SubtitleError):
        parse_subtitles("x" * (MAX_TRACK_BYTES + 1), "srt")
    many = "\n".join(
        f"{i}\n00:00:00,000 --> 00:00:01,000\nx\n" for i in range(MAX_CUES + 1)
    )
    with pytest.raises(SubtitleError):
        parse_subtitles(many, "srt")
    with pytest.raises(SubtitleError):
        parse_subtitles('<!DOCTYPE tt [<!ENTITY a "b">]><tt><body/></tt>', "ttml")
    with pytest.raises(SubtitleError):
        parse_subtitles("not a subtitle", "other")
    xss = "1\n00:00:01,000 --> 00:00:02,000\n<script>alert(1)</script>hi <i>there</i>\n"
    assert parse_subtitles(xss, "srt").cues[0].text == "hi there"
