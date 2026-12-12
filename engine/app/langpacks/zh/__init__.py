"""Chinese language pack: jieba segmentation, pypinyin readings, OpenCC script handling.

* Segmentation runs on the simplified form of the text (traditional input is folded with OpenCC
  when that keeps the character count), surfaces are always slices of the original text.
* `script` ("keep" | "simplified" | "traditional") controls `normalize` and the script of lemmas.
* `set_overrides` lets the user force merges ("图书馆员" as one word) and splits.
  DB-backed storage comes later; the hook only needs an iterable of overrides.
* `reading_style="zhuyin"` switches the reading from pinyin (tone marks) to bopomofo.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, Literal

from app.contracts import Token

from ..base import BaseLanguagePack

_SPLITS_FILE = Path(__file__).with_name("splits.txt")

Script = Literal["keep", "simplified", "traditional"]

_HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿\U00020000-\U0002fa1f々〇]")

_POS_FLAGS = [
    ("nr", "propn"), ("ns", "propn"), ("nt", "propn"), ("nz", "propn"),
    ("n", "noun"), ("t", "noun"), ("s", "noun"), ("f", "noun"), ("j", "noun"),
    ("vn", "verb"), ("v", "verb"), ("a", "adj"), ("b", "adj"), ("z", "adj"),
    ("d", "adv"), ("r", "pron"), ("m", "num"), ("q", "mw"), ("p", "prep"), ("c", "conj"),
    ("u", "part"), ("y", "part"), ("e", "interj"), ("o", "interj"), ("l", "phrase"),
    ("i", "phrase"), ("h", "prefix"), ("k", "suffix"), ("eng", "noun"),
]
_ASPECT = {
    "了": "perfective / change of state (了)",
    "过": "experiential (过)",
    "着": "durative / progressive (着)",
    "過": "experiential (过)",
}


def _pos(flag: str, surface: str) -> str:
    if flag == "x" or not any(c.isalnum() for c in surface):
        return "punct"
    for prefix, pos in _POS_FLAGS:
        if flag == prefix or (len(prefix) == 1 and flag.startswith(prefix)):
            return pos
    return "x"


@dataclass(frozen=True)
class ZhOverride:
    """User correction. kind="merge": always segment `text` as one word.
    kind="split": always segment `text` as `parts` (which must concatenate to `text`)."""

    kind: Literal["merge", "split"]
    text: str
    parts: tuple[str, ...] = ()

    @staticmethod
    def coerce(o: ZhOverride | Mapping[str, Any]) -> ZhOverride:
        if isinstance(o, ZhOverride):
            return o
        kind = o.get("kind") or o.get("op")
        parts = tuple(o.get("parts") or ())
        ov = ZhOverride(kind, o["text"], parts)  # type: ignore[arg-type]
        if ov.kind not in ("merge", "split"):
            raise ValueError(f"bad override kind {ov.kind!r}")
        if ov.kind == "split" and "".join(parts) != ov.text:
            raise ValueError("split parts must concatenate to the text")
        return ov


class ChinesePack(BaseLanguagePack):
    """Chinese: jieba words, pinyin readings."""
    code = "zh"

    def __init__(
        self,
        script: Script = "keep",
        reading_style: Literal["pinyin", "zhuyin"] = "pinyin",
        overrides: Iterable[ZhOverride | Mapping[str, Any]] = (),
    ) -> None:
        self.script: Script = script
        self.reading_style = reading_style
        self._overrides: list[ZhOverride] = [ZhOverride.coerce(o) for o in overrides]
        self._builtin_splits: dict[str, tuple[str, ...]] = {}

    # -- engines (all data ships inside the jieba / pypinyin / opencc wheels) -------------------
    @cached_property
    def _segmenters(self) -> tuple[Any, Any]:
        import logging

        import jieba  # type: ignore[import-untyped]
        from jieba import posseg  # type: ignore[import-untyped]

        jieba.setLogLevel(logging.WARNING)

        tk = jieba.Tokenizer()
        for line in _SPLITS_FILE.read_text(encoding="utf8").splitlines():
            fields = line.split()
            if len(fields) > 2 and not line.startswith("#"):
                tk.suggest_freq(tuple(fields[1:]), tune=True)
                self._builtin_splits[fields[0]] = tuple(fields[1:])
        for ov in self._overrides:
            if ov.kind == "merge":
                tk.add_word(ov.text, freq=max(tk.FREQ.get(ov.text, 0), 10_000_000))
            else:
                tk.suggest_freq(ov.parts, tune=True)
        return tk, posseg.POSTokenizer(tk)

    @cached_property
    def _t2s(self) -> Any:
        from opencc import OpenCC  # type: ignore[import-untyped]

        return OpenCC("t2s")

    @cached_property
    def _s2t(self) -> Any:
        from opencc import OpenCC  # type: ignore[import-untyped]

        return OpenCC("s2t")

    def set_overrides(self, overrides: Iterable[ZhOverride | Mapping[str, Any]]) -> None:
        """Replace the user's merge/split overrides (rebuilds the segmenter lazily)."""
        self._overrides = [ZhOverride.coerce(o) for o in overrides]
        self.__dict__.pop("_segmenters", None)

    # -- script helpers -------------------------------------------------------------------------
    def _fold(self, text: str) -> str:
        """Simplified form with the same length as `text` (else `text` itself)."""
        if not _HAN.search(text):
            return text
        s = str(self._t2s.convert(text))
        return s if len(s) == len(text) else text

    def _in_script(self, s: str) -> str:
        if self.script == "simplified":
            return str(self._t2s.convert(s))
        if self.script == "traditional":
            return str(self._s2t.convert(s))
        return s

    # -- LanguagePack ---------------------------------------------------------------------------
    def tokenize(self, text: str) -> list[Token]:
        if not text:
            return []
        seg_text = self._fold(text)
        _, pos_tk = self._segmenters
        pieces: list[tuple[int, int, str]] = []
        cursor = 0
        for pair in pos_tk.cut(seg_text):
            w, flag = pair.word, pair.flag
            i = seg_text.find(w, cursor)
            if i < 0:  # cannot happen for lossless jieba output; stay safe
                continue
            cursor = i + len(w)
            pieces.extend(self._apply_splits(i, w, flag))
        pinyin = self._char_readings(seg_text)
        toks: list[Token] = []
        for start, end, flag in ((p[0], p[1], p[2]) for p in pieces):
            surface = text[start:end]
            if not surface.strip():
                continue
            pos = _pos(flag, surface)
            word = pos != "punct"
            reading = None
            if word and _HAN.search(surface):
                reading = self._join_reading(surface, start, pinyin)
            toks.append(
                Token(
                    surface=surface,
                    lemma=self._in_script(surface) if word else surface,
                    reading=reading,
                    pos=pos,
                    start=start,
                    end=end,
                    isWord=word,
                )
            )
        return toks

    def _apply_splits(self, i: int, w: str, flag: str) -> list[Any]:
        user_merged = {o.text for o in self._overrides if o.kind == "merge"}
        parts_ = self._builtin_splits.get(w)
        if parts_ and w not in user_merged:
            out, p = [], i
            for part in parts_:
                out.append((p, p + len(part), flag))
                p += len(part)
            return out
        for ov in self._overrides:
            if ov.kind == "split" and ov.text == w:
                out, p = [], i
                for part in ov.parts:
                    out.append((p, p + len(part), flag))
                    p += len(part)
                return out
        return [(i, i + len(w), flag)]

    def _char_readings(self, text: str) -> dict[int, str]:
        """Context-aware reading per Han character (pypinyin segments each Han run itself)."""
        from pypinyin import Style, pinyin

        style = Style.BOPOMOFO if self.reading_style == "zhuyin" else Style.TONE
        out: dict[int, str] = {}
        for m in re.finditer(r"(?:[㐀-䶿一-鿿豈-﫿々〇])+", text):
            run = m.group()
            for k, item in enumerate(pinyin(run, style=style, errors="default")):
                out[m.start() + k] = item[0]
        return out

    def _join_reading(self, surface: str, start: int, pinyin: dict[int, str]) -> str:
        parts: list[str] = []
        buf = ""
        for k, ch in enumerate(surface):
            p = pinyin.get(start + k)
            if p is not None:
                if buf:
                    parts.append(buf)
                    buf = ""
                parts.append(p)
            else:
                buf += ch
        if buf:
            parts.append(buf)
        return " ".join(parts)

    def reading(self, tok: Token) -> str | None:
        return tok.reading

    def normalize(self, text: str) -> str:
        """NFKC, strip speaker dashes, tidy spaces; optional OpenCC script conversion."""
        text = unicodedata.normalize("NFKC", text)
        text = re.sub(r"^\s*[-－‐―]\s*", "", text, flags=re.MULTILINE)
        text = re.sub(r"[ \t　]+", " ", text).strip()
        if self.script == "simplified":
            return str(self._t2s.convert(text))
        if self.script == "traditional":
            return str(self._s2t.convert(text))
        return text

    def inflection_note(self, tok: Token, help_lang: str) -> str | None:
        # Chinese does not inflect; only aspect-marked verb units carry a note (English only).
        return tok.inflection

    def group(self, tokens: list[Token]) -> list[Token]:
        """Merge verb + aspect particle (吃了, 去过, 看着) into one unit with the verb's lemma."""
        out: list[Token] = []
        for t in tokens:
            if (
                out
                and t.surface in _ASPECT
                and t.pos == "part"
                and out[-1].pos == "verb"
                and out[-1].end == t.start
                and out[-1].inflection is None
            ):
                prev = out[-1]
                out[-1] = prev.model_copy(
                    update={
                        "surface": prev.surface + t.surface,
                        "reading": " ".join(x for x in (prev.reading, t.reading) if x) or None,
                        "end": t.end,
                        "inflection": _ASPECT[t.surface],
                    }
                )
            else:
                out.append(t)
        return out


PACK = ChinesePack()
