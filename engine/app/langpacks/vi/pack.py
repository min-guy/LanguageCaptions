"""Vietnamese: VnCoreNLP RDRSegmenter (default) with underthesea fallback.

Vietnamese spaces separate syllables, not words, so the segmenter decides word
boundaries. VnCoreNLP needs a JRE plus its jar and word-segmenter model, which live in the
local asset dir (``$LLA_ASSET_DIR/vncorenlp``, default ``~/.local/share/lla/assets/vncorenlp``).
They are installed once by :func:`setup_vncorenlp` (network); tokenization never downloads and
falls back to underthesea (pure Python, ~80% segmentation accuracy per A12.5 L3) when absent.

Deliberately skipped: the optional Han-Viet reading (``reading`` returns None); it needs a
Han-Viet table that is out of scope for this pack. Vietnamese has no inflection, so
``inflection_note`` only flags tokens that are compounds of several syllables.
"""

from __future__ import annotations

import os
import re
import shutil
import unicodedata
import urllib.request
from pathlib import Path
from typing import Any

from app.contracts import Token

from ..base import BaseLanguagePack

_RAW = "https://raw.githubusercontent.com/vncorenlp/VnCoreNLP/master/"
_FILES = {
    "VnCoreNLP-1.2.jar": "VnCoreNLP-1.2.jar",
    "models/wordsegmenter/vi-vocab": "models/wordsegmenter/vi-vocab",
    "models/wordsegmenter/wordsegmenter.rdr": "models/wordsegmenter/wordsegmenter.rdr",
}

_WORD_RE = re.compile(r"\w", re.UNICODE)
# ASS/SRT leftovers and speaker dashes that subtitles carry.
_TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]*\}")


def asset_dir() -> Path:
    """Folder of the VnCoreNLP asset."""
    base = os.environ.get("LLA_ASSET_DIR") or str(Path.home() / ".local/share/lla/assets")
    return Path(base) / "vncorenlp"


def vncorenlp_available(path: Path | None = None) -> bool:
    """Whether VnCoreNLP (Java word segmenter) is installed."""
    d = path or asset_dir()
    return all((d / rel).is_file() for rel in _FILES) and shutil.which("java") is not None


def setup_vncorenlp(path: Path | None = None) -> Path:
    """Download the VnCoreNLP jar + word-segmenter model (about 30 MB) into the asset dir.

    This is the only place that touches the network; call it from setup / "download everything".
    """
    d = path or asset_dir()
    for rel, dest in _FILES.items():
        target = d / dest
        if target.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        with urllib.request.urlopen(_RAW + rel, timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        tmp.replace(target)
    return d


class VietnamesePack(BaseLanguagePack):
    """Vietnamese: syllables joined into words (VnCoreNLP or dictionary longest match)."""
    code = "vi"

    def __init__(self, asset_path: Path | None = None, backend: str | None = None) -> None:
        """backend: None/'auto' (VnCoreNLP if present), 'vncorenlp' or 'underthesea'."""
        self._asset_path = asset_path
        self._forced = backend if backend in ("vncorenlp", "underthesea") else None
        self._seg: Any = None
        self._backend: str | None = None

    # -- backend selection -------------------------------------------------
    @property
    def backend(self) -> str:
        self._load()
        assert self._backend is not None
        return self._backend

    def _load(self) -> None:
        if self._backend is not None:
            return
        if self._forced != "underthesea" and vncorenlp_available(self._asset_path):
            try:
                self._seg = _load_vncorenlp(self._asset_path or asset_dir())
                self._backend = "vncorenlp"
                return
            except Exception:
                if self._forced == "vncorenlp":
                    raise
        elif self._forced == "vncorenlp":
            raise RuntimeError("VnCoreNLP assets/Java missing; run setup_vncorenlp()")
        self._backend = "underthesea"

    def _segment(self, text: str) -> list[str]:
        self._load()
        if self._backend == "vncorenlp":
            words: list[str] = []
            for sent in self._seg.word_segment(text):
                words.extend(sent.split(" "))
            return [w.replace("_", " ") if len(w) > 1 else w for w in words]
        from underthesea import word_tokenize  # type: ignore[import-untyped]

        return list(word_tokenize(text))

    # -- LanguagePack ------------------------------------------------------
    def normalize(self, text: str) -> str:
        # NFC composes tone marks; subtitles often arrive decomposed (a + U+0301).
        text = unicodedata.normalize("NFC", text)
        text = _TAG_RE.sub("", text)
        return text.replace(" ", " ")

    def tokenize(self, text: str) -> list[Token]:
        text = self.normalize(text)
        if not text.strip():
            return []
        words = self._segment(text)
        out: list[Token] = []
        pos = 0
        for w in words:
            if not w.strip():
                continue
            start = _find(text, w, pos)
            if start < 0:  # segmenter altered the string: skip rather than mis-anchor
                continue
            end = start + len(w)
            pos = end
            is_word = bool(_WORD_RE.search(w))
            surface = text[start:end]
            out.append(
                Token(
                    surface=surface,
                    lemma=surface.lower() if is_word else surface,
                    pos="X" if is_word else "PUNCT",
                    isWord=is_word,
                    start=start,
                    end=end,
                )
            )
        return out

    def reading(self, tok: Token) -> str | None:
        return tok.reading  # Hán-Việt is shown from the dictionary entry's reading (8F), not per token

    def inflection_note(self, tok: Token, help_lang: str) -> str | None:
        n = len(tok.surface.split())
        if tok.isWord and n > 1:
            return f"Compound word of {n} syllables (Vietnamese has no inflection)."
        return None


def _find(text: str, word: str, pos: int) -> int:
    """Locate `word` in `text` at/after pos, tolerating whitespace differences."""
    i = text.find(word, pos)
    if i >= 0:
        return i
    pat = r"\s+".join(re.escape(p) for p in word.split())
    m = re.compile(pat).search(text, pos) if pat else None
    return m.start() if m else -1


def _load_vncorenlp(path: Path) -> Any:
    import py_vncorenlp  # type: ignore[import-untyped]

    cwd = os.getcwd()
    try:
        return py_vncorenlp.VnCoreNLP(
            annotators=["wseg"], save_dir=str(path), max_heap_size="-Xmx512m"
        )
    finally:
        os.chdir(cwd)  # py_vncorenlp chdirs into save_dir


PACK = VietnamesePack()
