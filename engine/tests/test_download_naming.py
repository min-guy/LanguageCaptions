from pathlib import Path
from typing import Any

from app.media.downloads import _named, _sub_langs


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


def test_sub_langs_puts_original_first() -> None:
    langs = _sub_langs(_Engine(), "zh-Hans", "zh", None)
    assert langs[:3] == ["zh-Hans$", "zh-Hans-(?-i:[A-Z][A-Za-z]+)$", "zh-Hans-orig$"]
    assert {"zh$", "ja$", "en$"} <= set(langs)
    from yt_dlp.utils import orderedSet_from_options

    have = ("ja", "ja-JP", "ja-en", "en", "en-orig", "en-GB", "en-de", "zh-Hans", "zh-Hant", "fr")
    picked = list(orderedSet_from_options(_sub_langs(_Engine(), "ja"), {"all": have}, use_regex=True))
    assert picked[:2] == ["ja", "ja-JP"] and "ja-en" not in picked and "en-de" not in picked
    assert {"en", "en-orig", "en-GB"} <= set(picked) and "fr" not in picked
