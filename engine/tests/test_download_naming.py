from pathlib import Path
from typing import Any

from app.media.downloads import _named, norm_lang, pick_subtitles


class _Media:
    def get(self, _id: str) -> dict[str, Any]:
        return {"title": "My Show", "episode": "E01"}


class _Engine:
    media = _Media()

    class settings:
        @staticmethod
        def get() -> Any:
            return type("S", (), {"targetLangs": ["ja"], "helpLang": "en"})()


def test_named_moves_subtitles_with_video(tmp_path: Path) -> None:
    v = tmp_path / "url-abc.mp4"
    v.write_bytes(b"x")
    (tmp_path / "url-abc.zh-Hans.vtt").write_text("WEBVTT")
    (tmp_path / "url-abc.en.vtt").write_text("WEBVTT")
    dest = _named(_Engine(), "url-abc", v)
    assert dest.name == "My Show E01.mp4"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["My Show E01.en.vtt", "My Show E01.mp4", "My Show E01.zh-Hans.vtt"]


def test_subtitles_same_rule_for_every_site() -> None:
    youtube: dict[str, Any] = {"subtitles": {"ja": [], "live_chat": []},
               "automatic_captions": {k: [] for k in ("ja", "ja-orig", "ja-en", "en", "en-ja", "en-GB", "zh-Hans",
                                                      "zh-Hans-en", "fr", "de")}}
    assert pick_subtitles(youtube, ["ja", "en"]) == ["ja", "ja-orig", "en", "en-GB"]
    hls_site: dict[str, Any] = {"subtitles": {"jpn": [], "en-US": [], "fre": [], "und": [], "Forced": []}}
    assert pick_subtitles(hls_site, ["en", "ja"]) == ["en-US", "jpn", "und", "Forced"]
    assert pick_subtitles({"subtitles": {"ger": [], "deu": []}}, ["de"]) == ["ger", "deu"]
    assert pick_subtitles({}, ["ja"]) == []


def test_norm_lang() -> None:
    for code, want in (("ja", "ja"), ("jpn", "ja"), ("ja-JP", "ja"), ("en_US", "en"), ("zh-Hans", "zh"),
                       ("ger", "de"), ("Japanese", "ja"), ("vie", "vi"), ("und", None), ("", None), (None, None)):
        assert norm_lang(code) == want, code
