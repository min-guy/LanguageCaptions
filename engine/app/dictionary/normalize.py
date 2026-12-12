"""Key/reading normalisation. MIRRORS data-pipeline/src/dictpipe/norm.py (test_dictionary_build checks parity)."""

import re
import unicodedata

_TONE_MARKS = {
    "ā": "a1", "á": "a2", "ǎ": "a3", "à": "a4",
    "ē": "e1", "é": "e2", "ě": "e3", "è": "e4",
    "ī": "i1", "í": "i2", "ǐ": "i3", "ì": "i4",
    "ō": "o1", "ó": "o2", "ǒ": "o3", "ò": "o4",
    "ū": "u1", "ú": "u2", "ǔ": "u3", "ù": "u4",
    "ǖ": "v1", "ǘ": "v2", "ǚ": "v3", "ǜ": "v4", "ü": "v",
}  # fmt: skip
_NOISE = re.compile(r"[\s'’\-·・.,]")


def _kata_to_hira(s: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)


def _pinyin_numeric(s: str) -> str:
    s = s.replace("u:", "v")
    out = []
    for ch in s:
        rep = _TONE_MARKS.get(ch)
        out.append(ch if rep is None else rep[0] + ("\x01" + rep[1:] if len(rep) > 1 else ""))
    s = "".join(out)
    return re.sub(r"\x01(\d)([aeiouv]*)(ng(?![aeiouv])|n(?![aeiouv])|r(?![aeiouv])|)", r"\2\3\1", s)


def reading_norm(lang: str, reading: str | None) -> str | None:
    """Normalized reading used for matching (kana/pinyin forms folded per language)."""
    if not reading:
        return None
    s = unicodedata.normalize("NFKC", reading).lower()
    if lang == "zh":
        s = _pinyin_numeric(_NOISE.sub("", s))
        s = s.replace("5", "")
        return s or None
    if lang == "ja":
        s = _kata_to_hira(s)
    s = _NOISE.sub("", s)
    return s or None


def strip_tones(norm: str) -> str:
    """Pinyin without tone marks/numbers."""
    return re.sub(r"[0-9]", "", norm)


def key_norm(text: str) -> str:
    """NFKC + case-folded key for headword matching."""
    return unicodedata.normalize("NFKC", text).casefold().strip()
