"""Machine translations split over a sentence's cues are shown whole (panel and training screens)."""

from app.contracts import Cue, SubtitleTrack
from app.subtitles.store import with_translations
from app.subtitles.translate import GROUPING_V2, merge_sentences, sentence_translations


def _c(i: int, t0: int, t1: int, text: str) -> Cue:
    return Cue(id=f"c{i}", startMs=t0, endMs=t1, text=text)


def test_sentence_translation_rebuilt_from_parts() -> None:
    ko = [_c(0, 0, 1000, "비선생님"), _c(1, 1100, 2000, "잠시 드릴 말씀이"), _c(2, 2100, 3000, "있어요."),
          _c(3, 6000, 7000, "그래요.")]
    parts: list[str | None] = ["I'll give", "you a minute,", "Professor.", "Okay."]
    assert sentence_translations(ko, parts, "en") == ["I'll give you a minute, Professor."] * 3 + ["Okay."]


def test_with_translations_uses_whole_sentence_only_for_mt() -> None:
    ko = SubtitleTrack(id="ko", lang="ko", kind="human", cues=[_c(0, 0, 1000, "비선생님"), _c(1, 1100, 2000, "있어요.")])
    en = [_c(5, 0, 1000, "I'll give"), _c(6, 1100, 2000, "you a minute.")]
    mt = SubtitleTrack(id="en", lang="en", kind="mt", cues=en)
    out = with_translations([ko, mt], "en")[0].cues or []
    assert [c.translation for c in out] == ["I'll give you a minute."] * 2
    human = SubtitleTrack(id="en", lang="en", kind="human", cues=en)
    assert [c.translation for c in with_translations([ko, human], "en")[0].cues or []] == ["I'll give", "you a minute."]


def test_korean_and_japanese_lines_end_sentences_without_full_stops() -> None:
    ko = [_c(0, 0, 1000, "비개라는 사람인데"), _c(1, 1000, 2000, "감사원을 총괄하는 담당이야"), _c(2, 2100, 3000, "우리 편이지"),
          _c(3, 3100, 4000, "그럼 진작에 말해줬어야죠"), _c(4, 4100, 5000, "물은 적 없잖아")]
    assert merge_sentences(ko) == [[0, 1, 2, 3], [4]]  # old grouping: four lines, one "sentence"
    assert merge_sentences(ko, lang="ko") == [[0, 1], [2], [3], [4]]  # 인데 joins; 이야/지/죠/아 end
    ja = [_c(0, 0, 1000, "昨日は雨だったけど"), _c(1, 1000, 2000, "今日は晴れました"), _c(2, 2000, 3000, "行こうか")]
    assert merge_sentences(ja, lang="ja") == [[0, 1], [2]]


def test_old_tracks_are_read_with_the_grouping_they_were_made_with() -> None:
    ko = [_c(0, 0, 1000, "우리 편이지"), _c(1, 1100, 2000, "그럼 진작에 말해줬어야죠")]
    parts: list[str | None] = ["He's on our side.", "You should have told me."]
    assert sentence_translations(ko, parts, "en", src_lang="ko", origin=GROUPING_V2) == parts
    assert sentence_translations(ko, parts, "en", src_lang="ko", origin="mt") == [" ".join(parts)] * 2  # type: ignore[arg-type]
