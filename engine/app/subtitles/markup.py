"""Markup stripping and timestamp helpers shared by the parsers (C5: keep text only)."""

from __future__ import annotations

import html
import re

from app.subtitles.errors import MAX_CUE_TEXT_CHARS, SubtitleError

_ASS_BLOCK = re.compile(r"\{[^{}]*\}")
_ASS_OVERRIDE = re.compile(r"\{\\[^{}]*\}")
_HTML_TAG = re.compile(r"</?[A-Za-z][^<>]*>|<\d+:\d\d(?::\d\d)?[.,]\d+>|<!--.*?-->", re.DOTALL)
_SCRIPT = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.DOTALL | re.IGNORECASE)
_CTRL = re.compile("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f\\u200b\\u200e\\u200f\\u202a-\\u202e\\ufeff]")
_CLOCK = re.compile(r"^(?:(\d+):)?(\d+):(\d+)(?:[.,:](\d+))?$")


def parse_clock(s: str) -> int:
    """'hh:mm:ss,mmm' / 'mm:ss.mmm' / 'h:mm:ss.cc' -> ms. Fraction scales by digit count."""
    m = _CLOCK.match(s.strip())
    if not m:
        raise SubtitleError(f"bad timestamp {s!r}")
    h, mi, se, frac = m.groups()
    ms = ((int(h or 0) * 60 + int(mi)) * 60 + int(se)) * 1000
    if frac:
        ms += int(frac[:3].ljust(3, "0"))
    return ms


def strip_markup(text: str, *, ass: bool = False) -> str:
    """Remove HTML / ASS override tags, unescape entities, drop control chars."""
    pat = _ASS_BLOCK if ass else _ASS_OVERRIDE
    text = pat.sub(lambda m: "\n" if "\\N" in m.group() else "", text)
    if ass:
        text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    text = _SCRIPT.sub("", text)
    text = _HTML_TAG.sub("", text)
    text = html.unescape(text)
    text = _CTRL.sub("", text)
    text = "\n".join(re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.split("\n"))
    return text.strip("\n")[:MAX_CUE_TEXT_CHARS]
