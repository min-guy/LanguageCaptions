"""Russian: pymorphy3 (default, fast) with optional spaCy ``ru_core_news_*`` disambiguation.

* Tokens come from a regex tokenizer (keeps ``кто-то``, ``по-русски`` whole).
* Context: spaCy ``ru_core_news_sm`` (parser, NER and lemmatizer excluded: the lemmatizer alone
  costs ~1.4 s per 1,000 lines) tags POS + morphology on those tokens (~0.8 s per 1,000 lines);
  the pymorphy3 parse whose POS/case/number/gender/tense/aspect best agrees is chosen for the
  lemma and notes. Without the model (or ``LLA_RU_SPACY=0``) the pack falls back to
  pymorphy3's most frequent parse (~0.15 s per 1,000 lines, less accurate on homographs).
* ё/е: surfaces are kept as written. Lemmas follow the pymorphy3 dictionary (``ёлка``);
  :func:`fold_yo` gives the е-folded key that the dictionary layer should use for matching.
* Stress marks: tokens stay unstressed (``reading`` is part of the lexeme key); the stressed form
  (ко́шка) comes from the dictionary entry's reading, built from Wiktextract (8F). Combining
  acute accents in input are stripped by ``normalize``.
* Aspect pairs are not derivable from pymorphy3; notes state the aspect only.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache
from typing import Any

from app.contracts import Token

from ..base import BaseLanguagePack

_TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]*\}")
_WORD_RE = re.compile(r"\w", re.UNICODE)
_TOKEN_RE = re.compile(
    r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"  # words, incl. hyphenated
    r"|\d+(?:[.,:]\d+)*"  # numbers, times
    r"|[^\w\s]",  # single punctuation char
    re.UNICODE,
)

_POS = {
    "NOUN": "NOUN", "ADJF": "ADJ", "ADJS": "ADJ", "COMP": "ADJ", "VERB": "VERB", "INFN": "VERB",
    "PRTF": "VERB", "PRTS": "VERB", "GRND": "VERB", "NUMR": "NUM", "ADVB": "ADV", "NPRO": "PRON",
    "PRED": "ADV", "PREP": "ADP", "CONJ": "CCONJ", "PRCL": "PART", "INTJ": "INTJ",
}  # fmt: skip
_CASE = {
    "nomn": "nominative", "gent": "genitive", "datv": "dative", "accs": "accusative",
    "ablt": "instrumental", "loct": "prepositional", "voct": "vocative", "gen2": "genitive",
    "acc2": "accusative", "loc2": "prepositional",
}  # fmt: skip
_GENDER = {"masc": "masculine", "femn": "feminine", "neut": "neuter"}
_PERSON = {"1per": "1st", "2per": "2nd", "3per": "3rd"}
_ASPECT = {"perf": "perfective", "impf": "imperfective"}


def fold_yo(text: str) -> str:
    """Replace ё/Ё by е/Е (subtitles usually omit the diaeresis)."""
    return text.replace("ё", "е").replace("Ё", "Е")


class RussianPack(BaseLanguagePack):
    """Russian: pymorphy3 lemmas, case/aspect notes."""
    code = "ru"

    def __init__(self, use_spacy: bool | None = None, model: str | None = None) -> None:
        if use_spacy is None:
            use_spacy = os.environ.get("LLA_RU_SPACY", "1") not in ("", "0")
        self._use_spacy = use_spacy
        self._model_name = model or os.environ.get("LLA_RU_MODEL", "ru_core_news_sm")
        self._nlp: Any = None
        self._spacy_failed = False
        self._morph: Any = None
        self._parse: Any = None

    # -- resources -----------------------------------------------------------
    def _analyzer(self) -> Any:
        if self._morph is None:
            import pymorphy3  # type: ignore[import-untyped]

            self._morph = pymorphy3.MorphAnalyzer()
            self._parse = lru_cache(maxsize=50_000)(self._morph.parse)
        return self._morph

    def _spacy(self) -> Any:
        if self._nlp is None and self._use_spacy and not self._spacy_failed:
            try:
                import spacy

                self._nlp = spacy.load(self._model_name, exclude=["parser", "ner", "lemmatizer"])
            except (ImportError, OSError):
                self._spacy_failed = True
        return self._nlp

    # -- LanguagePack ------------------------------------------------------
    def normalize(self, text: str) -> str:
        text = unicodedata.normalize("NFC", text)
        text = text.replace("́", "").replace("̀", "")  # stress marks
        text = _TAG_RE.sub("", text)
        return text.replace(" ", " ")

    def tokenize(self, text: str) -> list[Token]:
        return self.tokenize_many([text])[0]

    def tokenize_many(self, texts: Iterable[str]) -> list[list[Token]]:
        self._analyzer()
        norm = [self.normalize(t) for t in texts]
        spans = [[(m.start(), m.end()) for m in _TOKEN_RE.finditer(t)] for t in norm]
        nlp = self._spacy()
        docs: list[Any] = [None] * len(norm)
        if nlp is not None:
            from spacy.tokens import Doc

            built = [
                Doc(
                    nlp.vocab,
                    words=[t[a:b] for a, b in sp],
                    spaces=[i + 1 < len(sp) and sp[i + 1][0] > sp[i][1] for i in range(len(sp))],
                )
                for t, sp in zip(norm, spans, strict=True)
            ]
            docs = list(nlp.pipe(built, batch_size=256))
        return [self._convert(t, sp, d) for t, sp, d in zip(norm, spans, docs, strict=True)]

    def _convert(self, text: str, spans: list[tuple[int, int]], doc: Any) -> list[Token]:
        out: list[Token] = []
        for i, (s, e) in enumerate(spans):
            w = text[s:e]
            if not _WORD_RE.search(w):
                out.append(_tok(w, w, "PUNCT", False, s, e))
            elif w[0].isdigit():
                out.append(_tok(w, w, "NUM", False, s, e))
            else:
                p = self._pick(self._parse(w), doc[i] if doc is not None else None)
                if p is None:
                    out.append(self._finish(w, w.lower(), "X", s, e, None))
                else:
                    pos = _pos(p)
                    lemma = p.normal_form
                    if pos == "PROPN":
                        lemma = lemma[:1].upper() + lemma[1:]
                    out.append(self._finish(w, lemma, pos, s, e, p))
        return out

    @staticmethod
    def _pick(parses: list[Any], t: Any) -> Any:
        if not parses:
            return None
        if t is None or len(parses) == 1:
            return parses[0]
        want_pos = t.pos_
        feats = _spacy_feats(t)
        best, best_score = parses[0], -1.0
        for rank, p in enumerate(parses):
            gr = p.tag.grammemes
            score = 3.0 * (_pos(p) == want_pos) + sum(1.0 for f in feats if f in gr)
            score -= rank * 0.01  # keep pymorphy's frequency order for ties
            if score > best_score:
                best, best_score = p, score
        return best

    def _finish(self, w: str, lemma: str, pos: str, s: int, e: int, p: Any) -> Token:
        tok = _tok(w, lemma, pos, True, s, e)
        if p is not None:
            tok.inflection = _note(p, lemma)
        return tok

    def reading(self, tok: Token) -> str | None:
        return tok.reading  # kept unstressed: readings are part of the lexeme key; stress comes from the dictionary entry (8F)

    def inflection_note(self, tok: Token, help_lang: str) -> str | None:
        return tok.inflection  # English only for now


def _tok(w: str, lemma: str, pos: str, is_word: bool, s: int, e: int) -> Token:
    return Token(surface=w, lemma=lemma, pos=pos, isWord=is_word, start=s, end=e)


_SP_FEATS = {
    "Case": {"Nom": "nomn", "Gen": "gent", "Dat": "datv", "Acc": "accs", "Ins": "ablt",
             "Loc": "loct"},
    "Number": {"Sing": "sing", "Plur": "plur"},
    "Gender": {"Masc": "masc", "Fem": "femn", "Neut": "neut"},
    "Tense": {"Past": "past", "Pres": "pres", "Fut": "futr"},
    "Aspect": {"Imp": "impf", "Perf": "perf"},
}  # fmt: skip


def _spacy_feats(t: Any) -> list[str]:
    out: list[str] = []
    for key, mapping in _SP_FEATS.items():
        for v in t.morph.get(key):
            if v in mapping:
                out.append(mapping[v])
    return out


def _pos(p: Any) -> str:
    tag = p.tag
    if {"Name", "Surn", "Patr", "Geox", "Orgn"} & set(tag.grammemes) and tag.POS == "NOUN":
        return "PROPN"
    return _POS.get(tag.POS or "", "X")


def _note(p: Any, lemma: str) -> str | None:
    tag = p.tag
    pos = tag.POS
    if pos is None:
        return None
    if pos in ("NOUN", "ADJF", "ADJS", "PRTF", "NPRO", "NUMR"):
        bits: list[str] = []
        if tag.case:
            bits.append(_CASE.get(tag.case, tag.case))
        if tag.number:
            bits.append("plural" if tag.number == "plur" else "singular")
        if tag.gender and tag.number != "plur":
            bits.append(_GENDER.get(tag.gender, tag.gender))
        if tag.animacy == "anim" and pos == "NOUN":
            bits.append("animate")
        if pos == "NOUN" and tag.case == "nomn" and tag.number == "sing":
            return f"{_GENDER.get(tag.gender, '')} noun".strip()
        if bits and p.word.lower() != lemma.lower():
            return f"{' '.join(bits)} of {lemma}"
        return None
    if pos in ("VERB", "INFN"):
        asp = _ASPECT.get(tag.aspect or "", "")
        if pos == "INFN":
            return f"{asp} infinitive".strip()
        if tag.tense == "past":
            who = _GENDER.get(tag.gender, "") if tag.number != "plur" else "plural"
            core = f"past tense {who}".strip()
        elif tag.person:
            num = "plural" if tag.number == "plur" else "singular"
            tense = "future" if tag.tense == "futr" else "present"
            core = f"{_PERSON.get(tag.person, '')} person {num} {tense}"
        elif tag.mood == "impr":
            core = "imperative"
        else:
            core = "finite form"
        return f"{asp} verb, {core} of {lemma}".replace("  ", " ").lstrip()
    if pos in ("PRTS", "GRND"):
        return f"{'participle' if pos == 'PRTS' else 'adverbial participle'} of {lemma}"
    if pos in ("COMP",):
        return f"comparative of {lemma}"
    return None


PACK = RussianPack()
