"""Subtitle parsers -> Cue[] plus word-timing side data (PRODUCTION_PLAN A7, C5).

Every parser returns a ``ParseResult``. Word timings are emitted as ``WordTiming`` with
``i`` = ordinal of the timed word; ``ParseResult.word_text[cue_id]`` holds the matching word
strings so the tokenize stage can remap ``i`` to token indices.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.contracts import Cue, WordTiming
from app.subtitles.errors import MAX_CUES, MAX_TRACK_BYTES, SubtitleError
from app.subtitles.markup import parse_clock, strip_markup

# --------------------------------------------------------------------------- types


@dataclass
class ParseResult:
    """Parsed cues plus detected format and language hint."""
    cues: list[Cue]
    word_text: dict[str, list[str]] = field(default_factory=dict)
    lang_hint: str | None = None
    format: str = ""


@dataclass
class _Raw:
    start: int
    end: int
    text: str
    segs: list[tuple[str, int, int]] | None = None  # (text, start, end) timed segments


def _make_words(segs: list[tuple[str, int, int]]) -> tuple[list[WordTiming], list[str]]:
    """Split timed segments on whitespace (evenly timing the pieces) into word timings."""
    words: list[WordTiming] = []
    texts: list[str] = []
    for text, s, e in segs:
        pieces = text.split()
        if not pieces:
            continue
        step = (e - s) / len(pieces) if e > s else 0
        for k, piece in enumerate(pieces):
            ws = int(s + step * k)
            we = int(s + step * (k + 1)) if e > s else s
            words.append(WordTiming(startMs=max(ws, 0), endMs=max(we, 0), i=len(words)))
            texts.append(piece)
    return words, texts


def _finish(raws: list[_Raw], fmt: str, lang_hint: str | None = None) -> ParseResult:
    if len(raws) > MAX_CUES:
        raise SubtitleError(f"too many cues ({len(raws)} > {MAX_CUES})")
    raws = sorted(raws, key=lambda r: (r.start, r.end))  # stable
    cues: list[Cue] = []
    word_text: dict[str, list[str]] = {}
    for n, r in enumerate(raws, 1):
        if not r.text.strip():
            continue
        cid = f"c{n:04d}"
        words = None
        if r.segs:
            w, t = _make_words(r.segs)
            if w:
                words, word_text[cid] = w, t
        cues.append(
            Cue(id=cid, startMs=max(r.start, 0), endMs=max(r.end, r.start, 0),
                text=r.text, words=words)
        )
    return ParseResult(cues, word_text, lang_hint, fmt)


# --------------------------------------------------------------------------- SRT / VTT

_TIMING = re.compile(
    r"((?:\d+:)?\d+:\d+[.,]\d+)\s*-->\s*((?:\d+:)?\d+:\d+[.,]\d+)(.*)"
)
_VTT_STAMP = re.compile(r"<(\d+:\d\d(?::\d\d)?[.,]\d+)>")


def _lines(body: str) -> list[str]:
    return body.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _timed_blocks(body: str, vtt: bool) -> tuple[list[_Raw], dict[str, str]]:
    lines = _lines(body)
    meta: dict[str, str] = {}
    out: list[_Raw] = []
    i, n = 0, len(lines)
    if vtt:  # header: WEBVTT + metadata lines until blank
        i = 1
        while i < n and lines[i].strip():
            if ":" in lines[i]:
                k, v = lines[i].split(":", 1)
                meta[k.strip().lower()] = v.strip()
            i += 1
    while i < n:
        m = _TIMING.search(lines[i])
        if not m:
            if vtt and re.match(r"(NOTE|STYLE|REGION)\b", lines[i]):
                while i < n and lines[i].strip():
                    i += 1
            i += 1
            continue
        start, end = parse_clock(m.group(1)), parse_clock(m.group(2))
        i += 1
        text_lines: list[str] = []
        while i < n and lines[i].strip():
            if _TIMING.search(lines[i]) or (
                lines[i].strip().isdigit() and i + 1 < n and _TIMING.search(lines[i + 1])
            ):
                break
            text_lines.append(lines[i])
            i += 1
        raw = "\n".join(text_lines)
        segs = _vtt_segments(raw, start, end) if vtt else None
        out.append(_Raw(start, end, strip_markup(raw), segs))
    return out, meta


def _vtt_segments(raw: str, start: int, end: int) -> list[tuple[str, int, int]] | None:
    parts = _VTT_STAMP.split(raw)
    if len(parts) < 3:
        return None
    times = [start] + [parse_clock(t) for t in parts[1::2]]
    texts = parts[0::2]
    segs = []
    for k, t in enumerate(texts):
        e = times[k + 1] if k + 1 < len(times) else end
        segs.append((strip_markup(t), times[k], max(e, times[k])))
    return segs


def parse_srt(body: str) -> ParseResult:
    """Parse SubRip."""
    raws, _ = _timed_blocks(body, vtt=False)
    return _finish(raws, "srt")


def parse_vtt(body: str) -> ParseResult:
    """Parse WebVTT (including inline word timing)."""
    raws, meta = _timed_blocks(body, vtt=True)
    return _finish(raws, "vtt", meta.get("language"))


# --------------------------------------------------------------------------- SBV / LRC

_SBV = re.compile(r"^(\d+:\d\d:\d\d[.,]\d+),(\d+:\d\d:\d\d[.,]\d+)\s*$")


def parse_sbv(body: str) -> ParseResult:
    """Parse YouTube SBV."""
    lines = _lines(body)
    raws: list[_Raw] = []
    i = 0
    while i < len(lines):
        m = _SBV.match(lines[i].strip())
        i += 1
        if not m:
            continue
        txt: list[str] = []
        while i < len(lines) and lines[i].strip():
            txt.append(lines[i])
            i += 1
        raws.append(_Raw(parse_clock(m.group(1)), parse_clock(m.group(2)),
                         strip_markup("\n".join(txt))))
    return _finish(raws, "sbv")


_LRC_TS = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
_LRC_WORD = re.compile(r"<(\d+):(\d+(?:[.:]\d+)?)>")
_LRC_DEFAULT_MS = 4000


def _lrc_ms(mm: str, ss: str) -> int:
    return int(mm) * 60_000 + round(float(ss.replace(":", ".")) * 1000)


def parse_lrc(body: str) -> ParseResult:
    """Parse LRC lyrics (line and enhanced word timing)."""
    offset = 0
    entries: list[tuple[int, str]] = []
    for line in _lines(body):
        line = line.strip()
        mo = re.match(r"\[offset:\s*([+-]?\d+)\]", line, re.IGNORECASE)
        if mo:
            offset = int(mo.group(1))
            continue
        stamps = list(_LRC_TS.finditer(line))
        if not stamps or stamps[0].start() != 0:
            continue
        text = line[stamps[-1].end():]
        for s in stamps:
            entries.append((_lrc_ms(s.group(1), s.group(2)) - offset, text))
    entries.sort(key=lambda e: e[0])
    raws: list[_Raw] = []
    for k, (start, text) in enumerate(entries):
        nxt = entries[k + 1][0] if k + 1 < len(entries) else start + _LRC_DEFAULT_MS
        segs = None
        wm = list(_LRC_WORD.finditer(text))
        if wm:
            times = [_lrc_ms(w.group(1), w.group(2)) - offset for w in wm]
            pieces = [text[w.end(): wm[j + 1].start() if j + 1 < len(wm) else len(text)]
                      for j, w in enumerate(wm)]
            segs = [(strip_markup(p), times[j], times[j + 1] if j + 1 < len(times) else nxt)
                    for j, p in enumerate(pieces)]
        clean = strip_markup(_LRC_WORD.sub("", text))
        if clean:
            raws.append(_Raw(max(start, 0), max(nxt, start), clean, segs))
    return _finish(raws, "lrc")


# --------------------------------------------------------------------------- ASS / SSA

_KARAOKE = re.compile(r"\{[^{}]*?\\k[fo]?(\d+)[^{}]*\}")


def _ass_time(s: str) -> int:
    return parse_clock(s)


def parse_ass(body: str) -> ParseResult:
    """Parse ASS/SSA (dialogue lines, karaoke timing)."""
    section = ""
    fmt: list[str] = []
    raws: list[_Raw] = []
    for line in _lines(body):
        line = line.strip()
        if line.startswith("["):
            section = line.lower()
            continue
        if "events" not in section:
            continue
        if line.lower().startswith("format:"):
            fmt = [f.strip().lower() for f in line.split(":", 1)[1].split(",")]
            continue
        if not line.lower().startswith("dialogue:"):
            continue  # Comment: lines and others are ignored
        if not fmt:
            fmt = ["layer", "start", "end", "style", "name", "marginl", "marginr",
                   "marginv", "effect", "text"]
        parts = line.split(":", 1)[1].lstrip().split(",", len(fmt) - 1)
        if len(parts) < len(fmt):
            continue
        row = dict(zip(fmt, parts, strict=True))
        text = row.get("text", "")
        if re.search(r"\\p[1-9]", text):  # vector drawing
            continue
        try:
            start, end = _ass_time(row["start"]), _ass_time(row["end"])
        except (KeyError, SubtitleError):
            continue
        segs = _ass_karaoke(text, start, end)
        raws.append(_Raw(start, end, strip_markup(text, ass=True), segs))
    return _finish(raws, "ass")


def _ass_karaoke(text: str, start: int, end: int) -> list[tuple[str, int, int]] | None:
    ms = list(_KARAOKE.finditer(text))
    if not ms:
        return None
    segs: list[tuple[str, int, int]] = []
    t = start
    for j, m in enumerate(ms):
        piece = text[m.end(): ms[j + 1].start() if j + 1 < len(ms) else len(text)]
        dur = int(m.group(1)) * 10
        segs.append((strip_markup(piece, ass=True), t, min(t + dur, max(end, t))))
        t += dur
    return segs


# --------------------------------------------------------------------------- TTML / srv3


def _safe_xml(body: str) -> ET.Element:
    if re.search(r"<!(DOCTYPE|ENTITY)", body, re.IGNORECASE):
        raise SubtitleError("XML DOCTYPE/ENTITY declarations are not allowed")
    try:
        return ET.fromstring(body.lstrip("\ufeff").encode("utf-8"))
    except ET.ParseError as e:
        raise SubtitleError(f"invalid XML: {e}") from e


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _ttml_time(s: str, frame_rate: float, tick_rate: float) -> int:
    s = s.strip()
    m = re.match(r"^(\d+(?:\.\d+)?)(h|m|s|ms|f|t)$", s)
    if m:
        v, unit = float(m.group(1)), m.group(2)
        mult = {"h": 3_600_000, "m": 60_000, "s": 1000, "ms": 1}
        if unit in mult:
            return round(v * mult[unit])
        return round(v / frame_rate * 1000) if unit == "f" else round(v / tick_rate * 1000)
    m = re.match(r"^(\d+):(\d+):(\d+):(\d+)(?:\.\d+)?$", s)  # hh:mm:ss:frames
    if m:
        h, mi, se, fr = (int(x) for x in m.groups())
        return ((h * 60 + mi) * 60 + se) * 1000 + round(fr / frame_rate * 1000)
    return parse_clock(s)


def _ttml_text(el: ET.Element) -> str:
    out = [el.text or ""]
    for ch in el:
        out.append("\n" if _local(ch.tag) == "br" else _ttml_text(ch))
        out.append(ch.tail or "")
    return "".join(out)


def parse_ttml(body: str) -> ParseResult:
    """Parse TTML / DFXP / EBU-TT-D."""
    root = _safe_xml(body)
    xml_lang = root.get("{http://www.w3.org/XML/1998/namespace}lang")
    attrs = {_local(k): v for k, v in root.attrib.items()}
    fr = float(attrs.get("frameRate", 30)) * (
        float(attrs.get("frameRateMultiplier", "1 1").split()[0])
        / float(attrs.get("frameRateMultiplier", "1 1").split()[-1])
    )
    tick = float(attrs.get("tickRate", 10_000_000))
    raws: list[_Raw] = []
    for p in root.iter():
        if _local(p.tag) != "p" or p.get("begin") is None:
            continue
        start = _ttml_time(p.get("begin", ""), fr, tick)
        if p.get("end"):
            end = _ttml_time(p.get("end", ""), fr, tick)
        elif p.get("dur"):
            end = start + _ttml_time(p.get("dur", ""), fr, tick)
        else:
            end = start
        raws.append(_Raw(start, end, strip_markup(_ttml_text(p))))
    return _finish(raws, "ttml", xml_lang)


def parse_srv3(body: str) -> ParseResult:
    """YouTube srv3 / timedtext XML: <p t= d=> with optional <s t=> word segments."""
    root = _safe_xml(body)
    raws: list[_Raw] = []
    for p in root.iter("p"):
        if p.get("t") is None:
            continue
        start = int(p.get("t", "0"))
        end = start + int(p.get("d", "0"))
        ss = list(p.iter("s"))
        if ss:
            starts = [start + int(s.get("t", "0")) for s in ss]
            segs = [(strip_markup(s.text or ""), starts[j],
                     starts[j + 1] if j + 1 < len(ss) else end) for j, s in enumerate(ss)]
            text = strip_markup("".join(s.text or "" for s in ss))
        else:
            segs, text = None, strip_markup(_ttml_text(p))
        raws.append(_Raw(start, end, text, segs))
    return _finish(raws, "srv3")


# --------------------------------------------------------------------------- JSON formats


def _load_json(body: str) -> Any:
    try:
        return json.loads(body.lstrip("\ufeff"))
    except json.JSONDecodeError as e:
        raise SubtitleError(f"invalid JSON: {e}") from e


def parse_json3(body: str) -> ParseResult:
    """Parse YouTube json3."""
    data = _load_json(body)
    events = data.get("events") if isinstance(data, dict) else None
    if not isinstance(events, list):
        raise SubtitleError("json3: missing 'events'")
    raws: list[_Raw] = []
    for ev in events:
        if not isinstance(ev, dict) or not isinstance(ev.get("segs"), list) or "tStartMs" not in ev:
            continue
        start = int(ev["tStartMs"])
        end = start + int(ev.get("dDurationMs", 0))
        parts = [(str(s.get("utf8", "")), start + int(s.get("tOffsetMs", 0)))
                 for s in ev["segs"] if isinstance(s, dict)]
        full = "".join(t for t, _ in parts)
        text = strip_markup(full)
        if not text:  # "\n" append events and window events
            continue
        segs = [(strip_markup(t), s, parts[j + 1][1] if j + 1 < len(parts) else end)
                for j, (t, s) in enumerate(parts)]
        has_offsets = any("tOffsetMs" in s for s in ev["segs"] if isinstance(s, dict))
        raws.append(_Raw(start, end, text, segs if has_offsets else None))
    return _finish(raws, "json3")


def parse_bilibili(body: str) -> ParseResult:
    """Bilibili subtitle JSON: {"body": [{"from": s, "to": s, "content": str}, ...]}."""
    data = _load_json(body)
    items = data.get("body") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise SubtitleError("bilibili: missing 'body'")
    raws = [
        _Raw(round(float(it["from"]) * 1000), round(float(it["to"]) * 1000),
             strip_markup(str(it.get("content", ""))))
        for it in items
        if isinstance(it, dict) and "from" in it and "to" in it
    ]
    lang = data.get("lang") if isinstance(data, dict) else None
    return _finish(raws, "bilibili", lang if isinstance(lang, str) else None)


# --------------------------------------------------------------------------- dispatch

PARSERS: dict[str, Callable[[str], ParseResult]] = {
    "srt": parse_srt,
    "vtt": parse_vtt,
    "ass": parse_ass,
    "ssa": parse_ass,
    "ttml": parse_ttml,
    "dfxp": parse_ttml,
    "json3": parse_json3,
    "srv3": parse_srv3,
    "bilibili": parse_bilibili,
    "lrc": parse_lrc,
    "sbv": parse_sbv,
}


def sniff_format(body: str) -> str | None:
    """Guess the subtitle format from the content."""
    head = body.lstrip("\ufeff \t\r\n")[:4096]
    if head.startswith("WEBVTT"):
        return "vtt"
    if re.search(r"^\[Script Info\]", head, re.MULTILINE | re.IGNORECASE) or re.search(r"^Dialogue:", head, re.MULTILINE):
        return "ass"
    if head.startswith("<"):
        if "<timedtext" in head:
            return "srv3"
        if re.search(r"<(\w+:)?tt[\s>]", head):
            return "ttml"
        return None
    if head.startswith("{") or re.match(r"\[\s*[\{\[]", head):
        low = head[:2048]
        if '"events"' in low:
            return "json3"
        if '"body"' in low or '"content"' in low:
            return "bilibili"
        return None
    if re.search(r"^\d+:\d\d:\d\d[.,]\d+,\d+:\d\d:\d\d[.,]\d+\s*$", head, re.MULTILINE):
        return "sbv"
    if re.search(r"-->", head):
        return "srt" if re.search(r"\d,\d{3}\s*-->", head) else "vtt"
    if re.search(r"^\[\d+:\d+(?:[.:]\d+)?\]", head, re.MULTILINE):
        return "lrc"
    return None


def parse_subtitles(body: str, fmt: str | None = None) -> ParseResult:
    """Parse ``body``; the sniffed format wins over a wrong/``other`` declared one."""
    if len(body.encode("utf-8", "ignore")) > MAX_TRACK_BYTES:
        raise SubtitleError(f"track exceeds {MAX_TRACK_BYTES} bytes")
    sniffed = sniff_format(body)
    chosen = sniffed or (fmt if fmt and fmt != "other" else None)
    if chosen is None or chosen not in PARSERS:
        raise SubtitleError(f"unrecognised subtitle format (declared {fmt!r})")
    res = PARSERS[chosen](body)
    if _image_track(res.cues):
        raise SubtitleError("this is the player's thumbnail-preview track (its lines are picture links), not subtitles")
    return res


# A player's seek-bar previews are WebVTT too: every cue is a picture (`sprite_0.webp#xywh=0,0,160,90`).
_IMAGE_CUE = re.compile(r"^\S+\.(?:jpe?g|png|webp|gif|avif|bmp)(?:\?\S*)?(?:#xywh=[\d,]+)?$|#xywh=\d+,\d+,\d+,\d+",
                        re.IGNORECASE)


def _image_track(cues: list[Cue]) -> bool:
    texts = [c.text.strip() for c in cues if c.text.strip()]
    return bool(texts) and sum(bool(_IMAGE_CUE.search(t)) for t in texts) * 2 > len(texts)
