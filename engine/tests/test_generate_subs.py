"""Missing subtitles made from two languages the video has (app/subtitles/generate.py)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_media_library import _wait_job

from app.ai import runtime, translators
from app.api.common import make_test_client
from app.contracts import Cue, SubtitleTrack
from app.subtitles.generate import aligned, pick_sources, to_vtt, zh_script_of


def _srt(lines: list[str], shift_ms: int = 0) -> str:
    def ts(ms: int) -> str:
        return f"00:00:{ms // 1000:02d},{ms % 1000:03d}"
    return "".join(f"{i + 1}\n{ts(i * 2000 + shift_ms)} --> {ts(i * 2000 + 1500 + shift_ms)}\n{t}\n\n"
                   for i, t in enumerate(lines))


EN = ["I told you so.", "What kind of hotel is this?", "You think I'm naive, don't you?"]
DE = ["Hab ich's nicht gesagt?", "Was für ein Hotel ist das?", "Du hältst mich für weltfremd, oder?"]
ZH_HANS = ["所以我不是说了吗", "这里可是那种旅馆啊", "你肯定觉得我不知人间险恶吧"]


@pytest.fixture
def media(tmp_path: Path) -> Iterator[tuple[Any, Any, str]]:
    client, app = make_test_client(tmp_path / "data")
    with client:
        client.put("/api/v1/settings", json={"helpLang": "en", "targetLangs": ["ko", "zh"], "user": {"autoTranslate": False}})
        app.state.engine.db.execute("INSERT INTO media(id, source, title, episode) VALUES (?,?,?,?)",
                                    ("m1", "local", "Ramune", "E15"))
        from app.subtitles.sessions import ingest_and_store

        eng = app.state.engine
        ingest_and_store(eng, "m1", {"format": "srt", "lang": "de", "kind": "human", "body": _srt(DE, 40)}, "m1-emb7")
        ingest_and_store(eng, "m1", {"format": "srt", "lang": "en", "kind": "human", "body": _srt(EN)}, "m1-emb5")
        ingest_and_store(eng, "m1", {"format": "srt", "lang": "zh", "kind": "human", "label": "Simplified",
                                     "body": _srt(ZH_HANS)}, "m1-emb3")
        yield client, app, "m1"
    for r in ("mt_lines", "gemini", "mt"):
        runtime.set_override(r, None)


def _generate(client: Any, mid: str, **body: Any) -> dict[str, Any]:
    j = client.post(f"/api/v1/media/{mid}/subtitles/generate", json=body)
    assert j.status_code == 200, j.text
    done = _wait_job(client, j.json()["jobId"])
    assert done["status"] == "done", done
    return done


def _track(client: Any, mid: str, tid: str) -> dict[str, Any]:
    return next(t for t in client.get(f"/api/v1/media/{mid}").json()["tracks"] if t["id"] == tid)


def test_korean_is_written_from_english_with_the_second_language_beside_each_line(media: Any) -> None:
    client, _, mid = media
    calls: list[dict[str, Any]] = []

    def lines(chunk: list[str], src: str, tgt: str, **kw: Any) -> list[str]:
        calls.append({"chunk": chunk, "src": src, "tgt": tgt, **kw})
        return [f"KO{i}" for i in range(len(chunk))]
    runtime.set_override("mt_lines", lines)
    done = _generate(client, mid, lang="ko")
    c = calls[0]
    assert (c["src"], c["tgt"], c["ref_lang"]) == ("en", "ko", "zh")  # English main, then the next-best language
    assert c["chunk"] == EN and c["refs"] == ZH_HANS                     # each line with the same moment's other text
    assert done["result"]["sources"] == ["m1-emb5", "m1-emb3"]
    t = _track(client, mid, "m1-gen-ko")
    assert t["lang"] == "ko" and t["kind"] == "mt" and "English + Chinese" in t["label"]
    assert [q["text"] for q in t["cues"]] == ["KO0", "KO1", "KO2"]
    assert t["cues"][0]["tokens"]  # split into words like any other track


def test_making_it_again_replaces_it_and_never_uses_its_own_result(media: Any) -> None:
    client, app, mid = media
    runtime.set_override("mt_lines", lambda chunk, src, tgt, **kw: [f"A:{t}" for t in chunk])
    _generate(client, mid, lang="ko")
    app.state.engine.db.execute("DELETE FROM ai_cache")
    runtime.set_override("mt_lines", lambda chunk, src, tgt, **kw: [f"B:{t}" for t in chunk])
    _generate(client, mid, lang="ko")
    tracks = [t for t in client.get(f"/api/v1/media/{mid}").json()["tracks"] if t["lang"] == "ko"]
    assert len(tracks) == 1 and tracks[0]["cues"][0]["text"] == "B:I told you so."


def test_traditional_chinese_is_converted_from_simplified_not_translated(media: Any) -> None:
    client, _, mid = media
    runtime.set_override("mt_lines", lambda *a, **k: pytest.fail("Chinese in the other script must not be translated"))
    _generate(client, mid, lang="zh", script="traditional")
    t = _track(client, mid, "m1-gen-zh-hant")
    assert t["cues"][1]["text"] == "這裡可是那種旅館啊" and "Traditional" in t["label"]


def test_simplified_chinese_target_asks_for_the_script(media: Any) -> None:
    client, app, mid = media
    app.state.engine.db.execute("DELETE FROM subtitle_track WHERE id='m1-emb3'")
    seen: list[str] = []
    def lines(chunk: list[str], src: str, tgt: str, **kw: Any) -> list[str]:
        seen.append(tgt)
        return [f"中{t}" for t in chunk]
    runtime.set_override("mt_lines", lines)
    _generate(client, mid, lang="zh", script="simplified")
    assert seen == ["zh-Hans"]
    assert "Simplified Chinese" in translators.prompt(["x"], "en", "zh-Hans", before=[], after=[])


def test_unsupported_language_is_refused(media: Any) -> None:
    client, _, mid = media
    assert client.post(f"/api/v1/media/{mid}/subtitles/generate", json={"lang": "fr"}).status_code == 422


def test_prompt_puts_the_second_language_under_each_line() -> None:
    p = translators.prompt(["I told you so.", "Hotel?"], "en", "ko", before=[], after=[],
                           refs=["所以我不是说了吗", ""], ref_lang="zh")
    assert "1. I told you so.\n   [Chinese: 所以我不是说了吗]\n2. Hotel?" in p
    assert "Korean" in p and "no brackets" in p


def test_alignment_by_time() -> None:
    main = [Cue(id="a", startMs=0, endMs=2000, text="A"), Cue(id="b", startMs=3000, endMs=4000, text="B"),
            Cue(id="c", startMs=9000, endMs=9500, text="C")]
    other = [Cue(id="x", startMs=100, endMs=1000, text="x1"), Cue(id="y", startMs=1000, endMs=2100, text="x2"),
             Cue(id="z", startMs=3900, endMs=6000, text="late")]  # only 100 ms over B: not the same line
    assert aligned(main, other) == ["x1 x2", "", ""]


def test_sources_and_script_detection() -> None:
    def t(i: str, lang: str, kind: str = "human", label: str | None = None, text: str = "x") -> SubtitleTrack:
        return SubtitleTrack(id=i, lang=lang, kind=kind, label=label,  # type: ignore[arg-type]
                             cues=[Cue(id="c", startMs=0, endMs=1, text=text)])
    main, second = pick_sources([t("vi", "vi"), t("de", "de"), t("en-mt", "en", "mt"), t("ru", "ru")], "ko")
    assert (main.id, second.id if second else None) == ("de", "ru")  # mt tracks never used as a source
    with pytest.raises(Exception, match="no subtitles in another language"):
        pick_sources([t("ko", "ko")], "ko")
    assert zh_script_of(t("a", "zh", label="CR_Chinese(Traditional)")) == "traditional"
    assert zh_script_of(t("b", "zh", label="Track 3", text="我們這個時候說話，這裡還沒開門")) == "traditional"
    assert zh_script_of(t("c", "zh", label="Track 3", text="我们这个时候说话，这里还没开门")) == "simplified"
    assert to_vtt([(0, 1500, "a --> b\n\nc")]).splitlines()[2:4] == ["00:00:00.000 --> 00:00:01.500", "a → b"]


def test_chosen_sources_are_used_in_that_order(media: Any) -> None:
    client, _, mid = media
    calls: list[dict[str, Any]] = []

    def lines(chunk: list[str], src: str, tgt: str, **kw: Any) -> list[str]:
        calls.append({"src": src, **kw})
        return [f"KO:{t}" for t in chunk]
    runtime.set_override("mt_lines", lines)
    done = _generate(client, mid, lang="ko", sources=["m1-emb7", "m1-emb3"])  # German main, Chinese beside it
    assert calls[0]["src"] == "de" and calls[0]["ref_lang"] == "zh" and calls[0]["refs"] == ZH_HANS
    assert done["result"]["sources"] == ["m1-emb7", "m1-emb3"]
    assert "German + Chinese" in _track(client, mid, "m1-gen-ko")["label"]


def test_one_chosen_source_means_no_second_language(media: Any) -> None:
    client, _, mid = media
    calls: list[dict[str, Any]] = []

    def lines(chunk: list[str], src: str, tgt: str, **kw: Any) -> list[str]:
        calls.append(kw)
        return [f"x{t}" for t in chunk]
    runtime.set_override("mt_lines", lines)
    _generate(client, mid, lang="ko", sources=["m1-emb5"])
    assert "refs" not in calls[0]


def test_chosen_sources_are_checked_before_anything_runs(media: Any) -> None:
    client, _, mid = media
    url = f"/api/v1/media/{mid}/subtitles/generate"
    bad = client.post(url, json={"lang": "de", "sources": ["m1-emb7"]})
    assert bad.status_code == 400 and "already in the language" in bad.json()["message"]
    assert client.post(url, json={"lang": "ko", "sources": ["nope"]}).status_code == 400
    assert client.post(url, json={"lang": "ko", "sources": ["m1-emb5", "m1-emb5"]}).status_code == 400
    assert client.post(url, json={"lang": "ko", "sources": ["a", "b", "c"]}).status_code == 422


def test_chosen_sources_translate_even_chinese_scripts(media: Any) -> None:
    client, _, mid = media
    seen: list[str] = []

    def lines(chunk: list[str], src: str, tgt: str, **kw: Any) -> list[str]:
        seen.append(f"{src}->{tgt}")
        return [f"繁{t}" for t in chunk]
    runtime.set_override("mt_lines", lines)
    _generate(client, mid, lang="zh", script="traditional", sources=["m1-emb5"])  # from English, not converted
    assert seen == ["en->zh-Hant"]
