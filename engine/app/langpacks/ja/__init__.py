"""Japanese language pack (SudachiPy mode A split, mode C for lookup lemmas)."""

from __future__ import annotations

import re
import threading
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.contracts import Token

from ..base import BaseLanguagePack

# --- POS mapping (Sudachi -> the lowercase vocabulary used in fixtures) -------------------------

_POS0 = {
    "代名詞": "pron",
    "動詞": "verb",
    "形容詞": "adj",
    "形状詞": "adj",
    "副詞": "adv",
    "連体詞": "det",
    "接続詞": "conj",
    "感動詞": "interj",
    "フィラー": "interj",
    "助動詞": "aux",
    "助詞": "part",
    "接尾辞": "suffix",
    "接頭辞": "prefix",
    "補助記号": "punct",
    "記号": "punct",
    "空白": "space",
}

_FORM_LABELS = {
    "未然形": "irrealis form",
    "連用形": "continuative form (masu-stem)",
    "仮定形": "conditional form (-eba)",
    "命令形": "imperative",
    "意志推量形": "volitional",
}

# aux lemma -> label (English)
_AUX_LABELS = {
    "ます": "polite",
    "た": "past",
    "ない": "negative",
    "ぬ": "negative",
    "ん": "negative",
    "ず": "negative (literary)",
    "まい": "negative volitional",
    "たい": "want to",
    "たがる": "want to (3rd person)",
    "れる": "passive/potential",
    "られる": "passive/potential",
    "せる": "causative",
    "させる": "causative",
    "う": "volitional",
    "よう": "volitional",
    "です": "polite copula",
    "だ": "copula",
    "そうだ": "looks like / hearsay",
    "らしい": "apparently",
    "ようだ": "seems like",
    "べし": "should",
    "ちゃう": "completive (colloquial)",
    "じゃう": "completive (colloquial)",
}

_TE_PARTS = {"て", "で"}
_COND_PARTS = {"ば"}
_LISTING_PARTS = {"たり", "だり"}
_MERGE_PARTS = _TE_PARTS | _COND_PARTS | _LISTING_PARTS

_AUXVERB_LABELS = {
    "いる": "ongoing/resultative state",
    "ある": "resultant state",
    "しまう": "completive (regret)",
    "おく": "in advance",
    "みる": "try doing",
    "くる": "coming to / becoming",
    "いく": "continuing / going on",
    "あげる": "doing for someone",
    "やる": "doing for someone",
    "くれる": "someone does for me",
    "くださる": "polite request",
    "もらう": "have someone do",
    "いただく": "humbly have someone do",
    "すぎる": "too much",
    "過ぎる": "too much",
    "始める": "begin to",
    "続ける": "continue to",
    "終わる": "finish",
    "出す": "start suddenly",
    "やすい": "easy to",
    "にくい": "hard to",
    "づらい": "hard to",
    "なさる": "honorific",
    "ほしい": "want someone to",
    "欲しい": "want someone to",
    "ください": "please",
    "下さい": "please",
    "ちゃう": "completive (colloquial)",
    "じゃう": "completive (colloquial)",
}

_KANA_RE = re.compile(r"[぀-ヿ一-鿿々〆ヶ]")


def _kata_to_hira(s: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)


@dataclass
class _Morph:
    surface: str
    lemma: str
    reading: str
    pos: tuple[str, ...]
    start: int
    end: int

    @property
    def p0(self) -> str:
        return self.pos[0]

    @property
    def p1(self) -> str:
        return self.pos[1] if len(self.pos) > 1 else "*"

    @property
    def cform(self) -> str:
        return self.pos[5] if len(self.pos) > 5 else "*"

    @property
    def ctype(self) -> str:
        return self.pos[4] if len(self.pos) > 4 else "*"

    @property
    def upos(self) -> str:
        if self.p0 == "名詞":
            if self.p1 == "固有名詞":
                return "propn"
            if self.p1 == "数詞":
                return "num"
            return "noun"
        return _POS0.get(self.p0, "x")

    @property
    def is_word(self) -> bool:
        return self.upos not in ("punct", "space") and bool(_KANA_RE.search(self.surface) or
                                                            self.surface.isalnum())


class JapanesePack(BaseLanguagePack):
    """Japanese: SudachiPy tokens, kana readings, conjugation notes."""
    code = "ja"

    # -- engine access ----------------------------------------------------------------------
    # Sudachi tokenizers must not be used concurrently: one pair per thread.
    _local = threading.local()

    def _thread_tok(self, mode: str) -> Any:
        tok = getattr(self._local, mode, None)
        if tok is None:
            from sudachipy import Dictionary  # type: ignore[import-untyped]

            dic = getattr(self._local, "dic", None) or Dictionary()
            self._local.dic = dic
            tok = dic.create(mode=_mode(mode))
            setattr(self._local, mode, tok)
        return tok

    @property
    def _tok_a(self) -> Any:
        return self._thread_tok("A")

    @property
    def _tok_c(self) -> Any:
        return self._thread_tok("C")

    def _analyze(self, text: str, tok: Any) -> list[_Morph]:
        out: list[_Morph] = []
        for m in tok.tokenize(text):
            out.append(
                _Morph(
                    surface=m.surface(),
                    lemma=_lemma(m),
                    reading=m.reading_form(),
                    pos=tuple(m.part_of_speech()),
                    start=m.begin(),
                    end=m.end(),
                )
            )
        return out

    # -- LanguagePack ---------------------------------------------------------------------------
    def tokenize(self, text: str) -> list[Token]:
        return [self._token(m) for m in self._analyze(text, self._tok_a) if m.upos != "space"]

    def _token(self, m: _Morph) -> Token:
        word = m.is_word
        reading = None
        if word:
            r = _kata_to_hira(m.reading)
            reading = r if r and _KANA_RE.search(r) else None
        return Token(
            surface=m.surface,
            lemma=m.lemma if word else m.surface,
            reading=reading,
            pos=m.upos,
            start=m.start,
            end=m.end,
            isWord=word,
            inflection=_own_label(m) if word else None,
        )

    def reading(self, tok: Token) -> str | None:
        return tok.reading

    def normalize(self, text: str) -> str:
        """NFKC (half-width kana, full-width latin/digits), strip speaker dashes, tidy spaces."""
        text = unicodedata.normalize("NFKC", text)
        text = re.sub(r"^\s*[-－‐―]\s*", "", text, flags=re.MULTILINE)
        text = re.sub(r"[ \t]+", " ", text)
        return text.strip()

    def inflection_note(self, tok: Token, help_lang: str) -> str | None:
        if not tok.inflection:
            return None
        # Only English is written so far; other help languages fall back to it.
        if tok.lemma and tok.lemma != tok.surface:
            return f"{tok.surface} = {tok.lemma} ({tok.inflection})"
        return tok.inflection

    def group(self, tokens: list[Token]) -> list[Token]:
        """Merge conjugation chains (verb/adj + auxiliaries, te-form + helper verbs) and
        compounds that mode C treats as a single lookup word."""
        if len(tokens) < 2:
            return tokens
        text = _rebuild(tokens)
        a_by_start = {m.start: m for m in self._analyze(text, self._tok_a)}
        c_morphs = self._analyze(text, self._tok_c)

        # 1. compounds: runs of tokens fully inside one mode-C morpheme
        units: list[list[Token]] = []
        i = 0
        while i < len(tokens):
            t = tokens[i]
            c = next((c for c in c_morphs if c.start <= t.start < c.end), None)
            run = [t]
            if c is not None and t.start == c.start and t.end < c.end:
                j = i + 1
                while j < len(tokens) and tokens[j].end <= c.end and tokens[j].start >= t.end:
                    run.append(tokens[j])
                    j += 1
                if run[-1].end != c.end:
                    run = [t]
            units.append(run)
            i += len(run)

        # 2. conjugation chains over the units
        out: list[Token] = []
        k = 0
        while k < len(units):
            head = units[k]
            head_m = a_by_start.get(head[0].start)
            c_head = next((c for c in c_morphs if c.start == head[0].start), None)
            multi_c = len(head) > 1 and c_head is not None
            if head_m is None or not head[0].isWord or head_m.upos not in ("verb", "adj") or (
                head_m.p0 == "形状詞"
            ):
                out.append(self._merge(head, c_head if multi_c else None, []))
                k += 1
                continue
            chain: list[_Morph] = []
            members = list(head)
            last: _Morph = a_by_start.get(head[-1].start, head_m)
            j = k + 1
            while j < len(units):
                nxt = units[j]
                nm = a_by_start.get(nxt[0].start)
                if nm is None or len(nxt) != 1 or not _continues(last, nm):
                    break
                chain.append(nm)
                members.extend(nxt)
                last = nm
                j += 1
            lemma_c = c_head if (c_head is not None and c_head.end <= members[-1].end) else None
            out.append(self._merge(members, lemma_c if multi_c else None, chain, head_m))
            k = j
        return out

    def _merge(
        self,
        members: list[Token],
        c: _Morph | None,
        chain: list[_Morph],
        head_m: _Morph | None = None,
    ) -> Token:
        first, last = members[0], members[-1]
        if len(members) == 1:
            return first
        surface = "".join(m.surface for m in members)
        reading = None
        if all(m.reading for m in members):
            reading = "".join(m.reading or "" for m in members)
        labels: list[str] = []
        for m in chain:
            lab = _chain_label(m)
            if lab and (not labels or labels[-1] != lab):
                labels.append(lab)
        if head_m is not None and not chain:
            own = _own_label(head_m)
            if own:
                labels.append(own)
        return first.model_copy(
            update={
                "surface": surface,
                "lemma": c.lemma if c is not None else first.lemma,
                "reading": reading,
                "end": last.end,
                "inflection": " + ".join(labels) if labels else first.inflection,
            }
        )


def _lemma(m: Any) -> str:
    lemma: str = m.dictionary_form() or m.surface()
    norm: str = m.normalized_form()
    # Sudachi keeps the archaic 〜ずる lemma for modern 〜じる verbs (信じ -> 信ずる).
    if lemma.endswith("ずる") and norm.endswith("じる"):
        return norm
    return lemma


def _mode(name: str) -> Any:
    from sudachipy import SplitMode  # type: ignore[import-untyped]

    return getattr(SplitMode, name)


def _rebuild(tokens: list[Token]) -> str:
    buf: list[str] = []
    pos = 0
    for t in tokens:
        if t.start > pos:
            buf.append(" " * (t.start - pos))
        buf.append(t.surface)
        pos = t.start + len(t.surface)
    return "".join(buf)


def _own_label(m: _Morph) -> str | None:
    """Label for a single morpheme's own conjugation form / function."""
    if m.p0 == "助動詞":
        base = _AUX_LABELS.get(m.lemma)
        if base and m.lemma == "た" and m.cform.startswith("仮定形"):
            return "conditional (-tara)"
        return base
    if m.p0 in ("動詞", "形容詞"):
        form = m.cform.split("-")[0]
        return _FORM_LABELS.get(form)
    return None


def _chain_label(m: _Morph) -> str | None:
    if m.p0 == "助詞":
        if m.lemma in _TE_PARTS:
            return "te-form"
        if m.lemma in _COND_PARTS:
            return "conditional"
        if m.lemma in _LISTING_PARTS:
            return "tari (listing)"
        return None
    if m.p0 == "助動詞":
        return _own_label(m)
    return _AUXVERB_LABELS.get(m.lemma) or _AUXVERB_LABELS.get(m.surface)


def _continues(last: _Morph, nxt: _Morph) -> bool:
    """Does `nxt` extend a conjugation chain whose last morpheme is `last`?"""
    if nxt.p0 == "助動詞":
        # copula after a verb chain (…んだ) stays a separate word only after a noun, not here
        return True
    if nxt.p0 == "助詞" and nxt.lemma in _MERGE_PARTS:
        return last.p0 in ("動詞", "形容詞", "助動詞")
    dependent = nxt.p1 == "非自立可能" and nxt.p0 in ("動詞", "形容詞")
    if dependent:
        if last.p0 == "助詞" and last.lemma in _TE_PARTS:
            return True
        if last.p0 in ("動詞", "形容詞", "助動詞") and last.cform.startswith("連用形"):
            return True
    if nxt.p0 == "接尾辞" and nxt.p1 in ("動詞的", "形容詞的"):
        return last.cform.startswith("連用形") or last.cform.startswith("語幹")
    return False


PACK = JapanesePack()
