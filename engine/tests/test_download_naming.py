from pathlib import Path
from typing import Any

import pytest

from app.media.downloads import _named, downloads_dir, file_title, norm_lang, pick_subtitles


class _Media:
    def get(self, _id: str) -> dict[str, Any]:
        return {"title": "My Show", "episode": "E01"}


class _Engine:
    media = _Media()

    class settings:
        @staticmethod
        def get() -> Any:
            return type("S", (), {"targetLangs": ["ja"], "helpLang": "en"})()


def test_named_moves_video_and_subtitles_into_the_library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path))
    work = downloads_dir(_Engine())
    v = work / "url-abc.mp4"
    v.write_bytes(b"x")
    (work / "url-abc.zh-Hans.vtt").write_text("WEBVTT")
    (work / "url-abc.en.vtt").write_text("WEBVTT")
    dest = _named(_Engine(), "url-abc", v)
    assert dest == tmp_path / "My Show E01.mp4"  # the library's top folder, where the app shows it
    assert sorted(p.name for p in tmp_path.iterdir() if not p.name.startswith(".")) == [
        "My Show E01.en.vtt", "My Show E01.mp4", "My Show E01.zh-Hans.vtt"]
    assert list(work.iterdir()) == []
    v.write_bytes(b"y")  # the same video saved again: a second file, the first is kept
    assert _named(_Engine(), "url-abc", v).name == "My Show E01 (2).mp4"


def test_file_title() -> None:
    assert file_title({"title": "MASHLE: MAGIC AND MUSCLES - Episode 1 | Re:ANIME"}) == "MASHLE - MAGIC AND MUSCLES - Episode 1"
    page = "https://amasian.tv/video/movies/when-the-last-sword-is-drawn/when-the-last-sword-is-drawn"
    assert file_title({"title": "Watch When the Last Sword Is Drawn (2003) - Amasian TV", "url": page}) == \
        "When the Last Sword Is Drawn (2003)"
    # a hyphen that isn't the site's name stays (show - episode)
    assert file_title({"title": "Mashle - Episode 2", "url": "https://reanime.cz/watch/x"}) == "Mashle - Episode 2"
    assert file_title({"title": "a/b?"}) == "a b"
    assert file_title({"title": "https://example.com/watch"}) == ""
    assert file_title(None) == ""


def test_unfinished_saves_move_out_of_the_old_downloads_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path))
    old = tmp_path / "Downloads" / ".ingest" / "abc123"
    old.mkdir(parents=True)
    (old / "meta.json").write_text("{}")
    work = downloads_dir(_Engine())
    assert (work / ".ingest" / "abc123" / "meta.json").is_file()
    assert not (tmp_path / "Downloads").exists()  # it was empty after that
    kept = tmp_path / "Downloads"
    (kept / ".ingest" / "x").mkdir(parents=True)
    (kept / "mine.mp4").write_bytes(b"v")  # a video of the user's: the folder stays
    downloads_dir(_Engine())
    assert (kept / "mine.mp4").is_file() and not (kept / ".ingest").exists()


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


def test_quality_choices_are_real_formats() -> None:
    from app.media.downloads import DEFAULT_QUALITY, format_for, format_sort_for

    assert format_for("720").startswith("bv*[height<=720]") and format_for("720").endswith(DEFAULT_QUALITY)
    assert format_for("1080p") == format_for("1080")
    assert format_for("best") == format_for(None) == DEFAULT_QUALITY  # yt-dlp's "best" is one file with sound (360p)
    assert format_for("bv*+ba") == "bv*+ba"  # a real format string stays
    assert format_sort_for("480")[0] == "res:480" and format_sort_for("best")[0] == "res:1080"


def test_unwrap_stream_proxy() -> None:
    from app.media.downloads import unwrap_proxy

    url = ("https://tsukuyomi.example/api/hls?ref=https%3A%2F%2Fmegaplay.example%2F"
           "&url=https%3A%2F%2Fcdn.example%2Fanime%2Fx%2Findex.m3u8")
    assert unwrap_proxy(url) == ("https://cdn.example/anime/x/index.m3u8",
                                 {"Referer": "https://megaplay.example/", "Origin": "https://megaplay.example"})
    assert unwrap_proxy("https://cdn.example/x/index.m3u8") is None
    assert unwrap_proxy("https://site.example/go?url=https://site.example/other.m3u8") is None  # same site: no proxy
    assert unwrap_proxy("https://p.example/?src=https://cdn.example/a.m3u8") == ("https://cdn.example/a.m3u8", {})


def test_proxied_stream_is_fetched_from_its_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The site's slow proxy is skipped: the video host is asked directly, with the referrer the proxy would send
    and without the page's cookies; the proxy is only the fallback."""
    import app.media.downloads as D

    monkeypatch.setenv("LLA_LIBRARY_DIR", str(tmp_path))
    calls: list[dict[str, Any]] = []

    def fake(engine: Any, payload: dict[str, Any], progress: Any) -> Path:
        calls.append(payload)
        p = D.downloads_dir(engine) / f"{payload['mediaId']}.mp4"
        p.write_bytes(b"v")
        return p

    monkeypatch.setattr(D, "run_ytdlp", fake)
    monkeypatch.setattr("app.media.library.process_media", lambda *a, **k: {})

    class Eng(_Engine):
        class db:
            @staticmethod
            def execute(*_a: Any) -> int:
                return 1

    proxy = "https://site.example/api/hls?ref=https%3A%2F%2Fplayer.example%2F&url=https%3A%2F%2Fcdn.example%2Fi.m3u8"
    D.download_job(Eng(), {"strategy": "captured", "url": proxy, "pageUrl": "https://site.example/watch/1",
                           "headers": {"User-Agent": "UA", "Cookie": "page=1", "Referer": "https://site.example/"},
                           "mediaId": "url-abc"}, lambda *_: None)
    assert [c["url"] for c in calls] == ["https://cdn.example/i.m3u8"]
    assert calls[0]["headers"] == {"User-Agent": "UA", "Referer": "https://player.example/", "Origin": "https://player.example"}
