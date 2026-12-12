"""Cue cleaning: styling leftovers, speaker tags, sound lines, roll-up caption dedup."""

from __future__ import annotations

import re
import unicodedata

from app.contracts import Cue, WordTiming

_BRACKETS = r"\[[^\]\n]*\]|\([^)\n]*\)|（[^）\n]*）|［[^］\n]*］|【[^】\n]*】|＜[^＞\n]*＞"
_BRACKET_RE = re.compile(_BRACKETS)
_MUSIC = re.compile(r"[♪♫♬🎵🎶]")
# "JOHN:" / "DR. SMITH:" (upper-case label) and "田中：" (full-width colon, short label)
_SPEAKER = re.compile(r"^(?:[A-ZА-ЯÄÖÜ][A-ZА-ЯÄÖÜ0-9 .'\-]{0,24}:\s+|[^\s：:]{1,10}：\s*)")
_DASH = re.compile(r"^[-–—‐]\s+")
_MIN_ROLLUP_DUP_MS = 250
_ROLLUP_GAP_MS = 100


def clean_line(line: str) -> str:
    """Strip sound descriptions, music lines, speaker labels and dialogue dashes."""
    if _MUSIC.search(line):
        return ""
    line = _BRACKET_RE.sub(" ", line)
    line = unicodedata.normalize("NFC", re.sub(r"\s+", " ", line)).strip()
    line = _DASH.sub("", line)
    line = _SPEAKER.sub("", line, count=1)
    return line.strip()


def _split(text: str) -> list[str]:
    return [ln for ln in text.split("\n") if ln.strip()]


def _drop_leading_words(cue: Cue, words: list[str] | None, removed: list[str]) -> tuple[
    list[WordTiming] | None, list[str] | None
]:
    if not cue.words or words is None:
        return None, None
    n = len(" ".join(removed).split())
    if n > len(words) or words[:n] != " ".join(removed).split():
        return None, None
    rest = [WordTiming(startMs=w.startMs, endMs=w.endMs, i=k) for k, w in enumerate(cue.words[n:])]
    return (rest or None), (words[n:] or None)


def dedupe_rollup(
    cues: list[Cue], word_text: dict[str, list[str]] | None = None
) -> list[Cue]:
    """Remove lines repeated from the previous cue (roll-up / auto captions).

    Mutates ``word_text`` entries for cues whose leading lines are removed.
    """
    word_text = word_text if word_text is not None else {}
    out: list[Cue] = []
    prev_lines: list[str] = []
    for cue in cues:
        lines = _split(cue.text)
        if out and lines:
            prev = out[-1]
            adjacent = cue.startMs <= max(prev.endMs, cue.startMs) and (
                cue.startMs - prev.endMs <= _ROLLUP_GAP_MS
            )
            if adjacent:
                if lines == prev_lines[-len(lines):] and (
                    cue.endMs - cue.startMs <= _MIN_ROLLUP_DUP_MS
                ):
                    out[-1] = prev.model_copy(update={"endMs": max(prev.endMs, cue.endMs)})
                    continue
                k = 0
                for cand in range(min(len(prev_lines), len(lines) - 1), 0, -1):
                    if prev_lines[-cand:] == lines[:cand]:
                        k = cand
                        break
                if k:
                    words, wtexts = _drop_leading_words(cue, word_text.get(cue.id), lines[:k])
                    if wtexts is None:
                        word_text.pop(cue.id, None)
                    else:
                        word_text[cue.id] = wtexts
                    cue = cue.model_copy(update={"text": "\n".join(lines[k:]), "words": words})
        prev_lines = lines
        out.append(cue)
    return out


def clean_cues(cues: list[Cue], word_text: dict[str, list[str]] | None = None) -> list[Cue]:
    """Full cleaning pass. Returns new cues sorted by start time."""
    cues = sorted(cues, key=lambda c: (c.startMs, c.endMs))
    cues = dedupe_rollup(cues, word_text)
    out: list[Cue] = []
    for cue in cues:
        lines = [clean_line(ln) for ln in cue.text.split("\n")]
        text = "\n".join(ln for ln in lines if ln)
        if not text:
            continue
        out.append(cue if text == cue.text else cue.model_copy(update={"text": text}))
    # fix zero/negative durations
    fixed: list[Cue] = []
    for k, c in enumerate(out):
        if c.endMs <= c.startMs:
            nxt = next((o.startMs for o in out[k + 1:] if o.startMs > c.startMs), None)
            end = c.startMs + 1000
            if nxt is not None:
                end = min(end, nxt)
            c = c.model_copy(update={"endMs": end})
        fixed.append(c)
    return fixed
