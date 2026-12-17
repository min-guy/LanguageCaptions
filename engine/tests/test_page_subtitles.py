"""Subtitle files a page lists (app/media/pagesubs.py), language labels as sites write them, thumbnail tracks."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.media import pagesubs
from app.media.downloads import norm_lang
from app.subtitles.parsers import SubtitleError, parse_subtitles

VTT = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n{}\n"


@pytest.mark.parametrize(("label", "lang"), [
    ("Japanese (SDH)", "ja"), ("chinese (simplified)", "zh"), ("Simplified Chinese", "zh"), ("English (Dubtitle)", "en"),
    ("portuguese (brazil)", "pt"), ("arabic", "ar"), ("fil", "tl"), ("nob", "nb"), ("ger", "de"), ("ja-JP", "ja"),
    ("English [CC]", "en"), ("sdh", None), ("und", None), ("", None),
])
def test_language_labels(label: str, lang: str | None) -> None:
    assert norm_lang(label) == lang


def test_language_from_file_name() -> None:
    assert pagesubs.lang_of({"url": "https://x.test/s/track_21_SDH_jpn.vtt"}) == "ja"
    assert pagesubs.lang_of({"url": "https://x.test/s/English.vtt"}) == "en"
    assert pagesubs.lang_of({"url": "https://x.test/s/track_3.vtt"}) is None
    assert pagesubs.lang_of({"url": "https://x.test/a.vtt", "lang": "korean"}) == "ko"


def test_thumbnail_track_is_not_subtitles() -> None:
    body = "WEBVTT\n\n" + "".join(
        f"00:00:{i:02d}.000 --> 00:00:{i + 1:02d}.000\nthumbnails/sprite_0.webp#xywh={i * 160},0,160,90\n\n"
        for i in range(5))
    with pytest.raises(SubtitleError, match="thumbnail"):
        parse_subtitles(body)
    assert parse_subtitles(VTT.format("A picture of a.png on the wall")).cues


def test_pick_wanted_languages() -> None:
    entries = [
        {"url": "https://s.test/1.vtt", "lang": "en", "label": "English"},
        {"url": "https://s.test/2.vtt", "lang": "en", "label": "English (Dubtitle)"},
        {"url": "https://s.test/3.vtt", "lang": "ja", "label": "Japanese (SDH)"},
        {"url": "https://s.test/4.vtt", "label": "arabic"},
        {"url": "https://s.test/5.vtt", "label": "chinese (traditional)"},
        {"url": "https://s.test/6.vtt", "label": "korean"},
        {"url": "https://s.test/1.vtt", "lang": "en"},  # listed twice
        {"url": "blob:https://s.test/x"},
    ]
    got = pagesubs.pick(entries, ["ja", "zh", "en"], have={"ko"})
    assert [(e["url"][-5:], lang) for e, lang in got] == [
        ("3.vtt", "ja"), ("1.vtt", "en"), ("2.vtt", "en"), ("5.vtt", "zh")]


def _engine() -> Any:
    settings = SimpleNamespace(targetLangs=["ja", "zh"], helpLang="en")
    return SimpleNamespace(settings=SimpleNamespace(get=lambda: settings), media=SimpleNamespace(get=lambda _id: None),
                           net=SimpleNamespace(guard=lambda _what: None))


def test_save_writes_sidecars(tmp_path: Path) -> None:
    video = tmp_path / "url-abc.mp4"
    video.write_bytes(b"video")
    (tmp_path / "url-abc.en.vtt").write_text(VTT.format("from the stream"))
    seen: list[tuple[str, str | None]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((str(req.url), req.headers.get("referer")))
        path = req.url.path
        if path.endswith("ja.vtt"):
            return httpx.Response(200, text=VTT.format("こんにちは"))
        if path.endswith("zh.vtt"):
            return httpx.Response(200, text="<html>blocked</html>")
        if path.endswith("thumbs.vtt"):
            return httpx.Response(200, text=VTT.format("sprite.jpg#xywh=0,0,1,1"))
        return httpx.Response(404)

    payload = {"mediaId": "url-abc", "pageUrl": "https://page.test/watch/1", "headers": {"User-Agent": "UA"},
               "subtitles": [
                   {"url": "https://proxy.test/subtitles?url=https%3A%2F%2Fsubs.test%2Fja.vtt&referer=https://p.test/",
                    "lang": "ja"},
                   {"url": "https://subs.test/zh.vtt", "label": "chinese (simplified)"},
                   {"url": "https://subs.test/en.vtt", "label": "English"},  # English is already saved
                   {"url": "https://subs.test/thumbs.vtt"},
               ]}
    assert pagesubs.save(_engine(), payload, video, httpx.MockTransport(handler)) == 1
    assert (tmp_path / "url-abc.ja.vtt").read_text().endswith("こんにちは\n")
    assert not list(tmp_path.glob("url-abc.zh*")) and not list(tmp_path.glob("url-abc.page*"))
    assert ("https://subs.test/ja.vtt", "https://p.test/") in seen  # the real address, with the proxy's referrer
    assert not any("en.vtt" in u for u, _ in seen)


def test_save_without_list(tmp_path: Path) -> None:
    assert pagesubs.save(_engine(), {"mediaId": "x"}, tmp_path / "x.mp4") == 0
