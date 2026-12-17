"""Subtitles in a language the video has none in, made from the subtitles it does have.

A downloaded episode often carries a dozen subtitle languages but not the one being learned (2026-12-16: a
Crunchyroll release with Chinese, English, German, Russian, Vietnamese… and no Japanese or Korean). The missing
language is written by the line translator from two existing tracks at once: the main source line by line, and
for each line the second language's subtitle for the same moment beside it. Two translations of the same dialogue
settle what one leaves open (who speaks, politeness, dropped subjects), so the result is closer to what was said
than a translation of either alone.

Chinese in the other script is not translated: an existing Simplified track becomes Traditional (and back) with
OpenCC, character by character.

The result is stored like any other subtitle file (kind `mt`, so it is never mistaken for a human track): it is
split into words and gets lookups and the help-language line like the rest.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Literal

from app.contracts import Cue, SubtitleTrack

log = logging.getLogger(__name__)

Script = Literal["simplified", "traditional"]
LANGS = ("ja", "ko", "zh", "vi", "de", "ru", "en")
# Source preference after the language itself: English first (the translators know it best), then languages
# whose subtitles keep the most of the dialogue (subjects, politeness) for the East Asian targets.
_SOURCE_ORDER = ("en", "ja", "zh", "ko", "de", "ru", "vi")


class GenerateError(RuntimeError):
    """Nothing to make the subtitles from, or the language is not supported."""


def zh_script_of(track: SubtitleTrack) -> Script:
    """Which script a Chinese track is in: its label (Traditional, 繁體, zh-TW…), else its characters."""
    import re

    label = track.label or ""
    if re.search(r"trad|繁|hant|zh[-_]?(tw|hk|mo)|taiwan|hong ?kong", label, re.IGNORECASE):
        return "traditional"
    if re.search(r"simp|简|簡|hans|zh[-_]?(cn|sg)|mainland", label, re.IGNORECASE):
        return "simplified"
    text = "".join(c.text for c in (track.cues or [])[:200])
    try:
        from opencc import OpenCC  # type: ignore[import-untyped]

        as_simp = OpenCC("t2s").convert(text)
    except Exception:  # noqa: BLE001
        return "simplified"
    changed = sum(1 for a, b in zip(text, as_simp, strict=False) if a != b)
    return "traditional" if changed > max(2, len(text) // 200) else "simplified"


def track_id(media_id: str, lang: str, script: Script | None) -> str:
    return f"{media_id}-gen-{lang}" + ("-hant" if lang == "zh" and script == "traditional" else "")


def pick_sources(tracks: list[SubtitleTrack], lang: str) -> tuple[SubtitleTrack, SubtitleTrack | None]:
    """The main source and the second language (None if the video has only one other language)."""
    usable = [t for t in tracks if t.kind != "mt" and t.cues and t.lang not in ("und", lang)]
    if not usable:
        raise GenerateError("this video has no subtitles in another language to make them from")

    def rank(t: SubtitleTrack) -> tuple[int, int, int]:
        lr = _SOURCE_ORDER.index(t.lang) if t.lang in _SOURCE_ORDER else len(_SOURCE_ORDER)
        kind = {"human": 0, "user_file": 1, "auto": 2}.get(str(t.kind), 3)
        return (lr, kind, -len(t.cues or []))

    usable.sort(key=rank)
    main = usable[0]
    second = next((t for t in usable[1:] if t.lang != main.lang), None)
    return main, second


def aligned(main: list[Cue], other: list[Cue], *, min_overlap: float = 0.3) -> list[str]:
    """For each main cue, the text of the other track's cues on screen at the same time ("" if none)."""
    out: list[str] = []
    j = 0
    for c in main:
        while j < len(other) and other[j].endMs <= c.startMs:
            j += 1
        parts: list[str] = []
        k = j
        span = max(1, c.endMs - c.startMs)
        while k < len(other) and other[k].startMs < c.endMs:
            o = other[k]
            overlap = min(c.endMs, o.endMs) - max(c.startMs, o.startMs)
            if overlap > 0 and overlap >= min_overlap * min(span, max(1, o.endMs - o.startMs)):
                parts.append(" ".join(o.text.split()))
            k += 1
        out.append(" ".join(parts))
    return out


def to_vtt(cues: list[tuple[int, int, str]]) -> str:
    def ts(ms: int) -> str:
        h, rem = divmod(max(0, ms), 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, ms3 = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d}.{ms3:03d}"

    blocks = ["WEBVTT", ""]
    for start, end, text in cues:
        body = "\n".join(line for line in text.replace("-->", "→").splitlines() if line.strip())
        if not body:
            continue
        blocks += [f"{ts(start)} --> {ts(end)}", body, ""]
    return "\n".join(blocks)


def chosen_sources(tracks: list[SubtitleTrack], lang: str, ids: list[str]) -> tuple[SubtitleTrack, SubtitleTrack | None]:
    """The tracks the user picked (main first, then an optional second), checked."""
    if not 1 <= len(ids) <= 2 or len(set(ids)) != len(ids):
        raise GenerateError("choose one or two different subtitle tracks to make them from")
    by_id = {str(t.id): t for t in tracks}
    picked: list[SubtitleTrack] = []
    for i in ids:
        t = by_id.get(i)
        if t is None or not t.cues:
            raise GenerateError(f"the subtitle track {i!r} isn't part of this video (or is empty)")
        if t.kind == "mt":
            raise GenerateError(f"{t.label or i} is itself a machine translation; choose subtitles made by people")
        if t.lang == lang:
            raise GenerateError(f"{t.label or i} is already in the language being made")
        picked.append(t)
    return picked[0], picked[1] if len(picked) > 1 else None


def generate_track(engine: Any, media_id: str, lang: str, *, script: Script | None = None,
                   sources: list[str] | None = None,
                   progress: Callable[[float, str], object] | None = None) -> dict[str, Any]:
    """Make and store `lang` subtitles for a media item from its other tracks. Returns what was made.

    `sources`: track ids chosen by the user (main, then an optional second language); else picked here."""
    from app.subtitles.sessions import (
        group_tracks,
        help_lang_for,
        ingest_and_store,
        refresh_sessions,
    )

    if lang not in LANGS:
        raise GenerateError(f"subtitles can't be made in {lang!r}")
    if lang != "zh":
        script = None
    say = progress or (lambda f, m: None)
    tracks = group_tracks(engine, media_id)
    tid = track_id(media_id, lang, script)
    tracks = [t for t in tracks if t.id != tid]  # remaking: never translate the old result

    # Chinese in the other script: convert, don't translate.
    if lang == "zh" and script and not sources:
        other = [t for t in tracks if t.lang == "zh" and t.kind != "mt" and t.cues and zh_script_of(t) != script]
        if other:
            from opencc import OpenCC  # type: ignore[import-untyped]

            cc = OpenCC("s2twp" if script == "traditional" else "tw2sp")  # Taiwan usage, where most Traditional subtitles come from
            src = other[0]
            say(0.3, "Converting the Chinese subtitles")
            cues = [(c.startMs, c.endMs, cc.convert(c.text)) for c in src.cues or []]
            label = f"{'Traditional' if script == 'traditional' else 'Simplified'} Chinese, converted from {src.label or 'the other script'}"
            return _store(engine, media_id, tid, lang, label, cues, [str(src.id)], ingest_and_store, refresh_sessions,
                          help_lang_for, say)

    main, second = chosen_sources(tracks, lang, sources) if sources else pick_sources(tracks, lang)
    from app.ai import runtime, translators
    from app.ai.llm_tasks import name
    from app.subtitles.translate import _media_title, translate_track

    # what to write: the script too, for Chinese
    tgt = {"simplified": "zh-Hans", "traditional": "zh-Hant"}.get(script or "", lang) if lang == "zh" else lang
    main_cues = list(main.cues or [])
    total = max(1, len(main_cues))
    sources = [str(main.lang)] + ([str(second.lang)] if second else [])
    say(0.02, f"Writing {name(tgt)} from {' + '.join(name(s) for s in sources)}")
    if translators.choose(engine) is not None:
        refs = aligned(main_cues, list(second.cues or [])) if second else None

        def on_window(start: int, res: list[str]) -> None:
            say(min(0.9, (start + len(res)) / total * 0.9), f"Written {start + len(res)}/{total} lines")

        texts, info = translators.translate_lines(
            engine, [c.text for c in main_cues], str(main.lang), tgt, title=_media_title(engine, media_id),
            on_window=on_window, refs=refs, ref_lang=str(second.lang) if second else None)
        provider = "Gemini" if info["provider"] == "gemini" else "local model"
        cues = [(c.startMs, c.endMs, t) for c, t in zip(main_cues, texts, strict=True)]
    else:  # sentence MT only (NLLB): one source, no context
        mt = translate_track(main, tgt, runtime.translate)
        cues = [(c.startMs, c.endMs, c.text) for c in mt.cues or []]
        info, provider, sources = {}, "sentence MT", sources[:1]
    script_name = {"simplified": "Simplified ", "traditional": "Traditional "}.get(script or "", "")
    label = (f"{script_name}{name(lang)} machine translation from {' + '.join(name(s) for s in sources)} · {provider}")
    used = [str(main.id)] + ([str(second.id)] if second and len(sources) > 1 else [])
    res = _store(engine, media_id, tid, lang, label, cues, used, ingest_and_store, refresh_sessions, help_lang_for, say)
    return {**res, **{k: v for k, v in info.items() if k in ("provider", "fallbackWindows", "errors")}}


def _store(engine: Any, media_id: str, tid: str, lang: str, label: str, cues: list[tuple[int, int, str]],
           sources: list[str], ingest_and_store: Any, refresh_sessions: Any, help_lang_for: Any,
           say: Callable[[float, str], object]) -> dict[str, Any]:
    say(0.93, "Splitting into words")
    upload = {"format": "vtt", "lang": lang, "kind": "mt", "label": label, "body": to_vtt(cues)}
    track = ingest_and_store(engine, media_id, upload, tid, help_lang=help_lang_for(engine), record_seen=False)
    refresh_sessions(engine, media_id)
    return {"trackId": track.id, "lang": lang, "cues": len(track.cues or []), "label": label, "sources": sources}
