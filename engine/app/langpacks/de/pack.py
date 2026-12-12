"""German: spaCy ``de_core_news_*`` + separable-verb grouping + compound hints.

* Model: ``de_core_news_md`` for development (installed as a local wheel via uv); set
  ``LLA_DE_MODEL=de_core_news_lg`` (after installing that wheel) for the plan's `lg` model.
* Separable verbs: a token with dependency ``svp`` (verb particle) is linked to its verb head.
  ``group()`` gives both tokens the unit lemma (``anrufen``) and an explanatory note; the two
  tokens keep their own character spans because the words are not adjacent
  ("Ruf mich morgen an").
* Compounds: ``compound-split`` (ngram-based, bundled data, no download) proposes a split for long
  nouns; reported in the inflection note only when the score is confident.
* Reading aid: nouns get their article (der/die/das) as ``reading`` for gender colouring.
* ``inflection_note`` text is English only for now (help_lang is accepted for the API).
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from pydantic import PrivateAttr

from app.contracts import Token

from ..base import BaseLanguagePack

_TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]*\}")
_WORD_RE = re.compile(r"\w", re.UNICODE)
_ARTICLE = {"Masc": "der", "Fem": "die", "Neut": "das"}
_GENDER_NAME = {"Masc": "masculine", "Fem": "feminine", "Neut": "neuter"}
_CASE = {"Nom": "nominative", "Acc": "accusative", "Dat": "dative", "Gen": "genitive"}
_PERSON_NUM = {"1": "1st", "2": "2nd", "3": "3rd"}


class _DeToken(Token):
    """Token plus the (non-serialized) dependency link needed by group()."""

    _svp_head: int | None = PrivateAttr(default=None)  # index of the verb this particle belongs to
    _is_verb: bool = PrivateAttr(default=False)


class GermanPack(BaseLanguagePack):
    """German: spaCy tokens + lemmas, separable-verb grouping, compound hints, article as reading."""
    code = "de"

    def __init__(self, model: str | None = None) -> None:
        self._model_name = model or os.environ.get("LLA_DE_MODEL", "de_core_news_md")
        self._nlp: Any = None
        self._splitter: Any = None

    def _load(self) -> Any:
        if self._nlp is None:
            import spacy

            # NER is not needed; the rest is required for lemma/morph/svp.
            self._nlp = spacy.load(self._model_name, exclude=["ner"])
        return self._nlp

    def normalize(self, text: str) -> str:
        text = unicodedata.normalize("NFC", text)
        text = _TAG_RE.sub("", text)
        return text.replace(" ", " ")

    # -- tokenization ------------------------------------------------------
    def tokenize(self, text: str) -> list[Token]:
        return self.tokenize_many([text])[0]

    def tokenize_many(self, texts: Iterable[str]) -> list[list[Token]]:
        """Batch API (spaCy ``nlp.pipe``); much faster than per-line calls."""
        nlp = self._load()
        norm = [self.normalize(t) for t in texts]
        return [self._convert(doc) for doc in nlp.pipe(norm, batch_size=256)]

    def _convert(self, doc: Any) -> list[Token]:
        out: list[Token] = []
        index: dict[int, int] = {}  # spaCy token index -> output index
        for t in doc:
            if t.is_space:
                continue
            is_word = bool(_WORD_RE.search(t.text))
            tok = _DeToken(
                surface=t.text,
                lemma=_lemma(t) if is_word else t.text,
                pos=t.pos_ or "X",
                isWord=is_word,
                start=t.idx,
                end=t.idx + len(t.text),
            )
            tok._is_verb = t.pos_ in ("VERB", "AUX")
            if t.pos_ in ("NOUN", "PROPN"):
                g = t.morph.get("Gender")
                if g and g[0] in _ARTICLE and t.pos_ == "NOUN":
                    tok.reading = _ARTICLE[g[0]]
            tok.inflection = self._note(t, tok)
            index[t.i] = len(out)
            out.append(tok)
        for t in doc:
            if t.dep_ == "svp" and t.i in index and t.head.i in index and t.head.i != t.i:
                svp_tok = out[index[t.i]]
                assert isinstance(svp_tok, _DeToken)
                svp_tok._svp_head = index[t.head.i]
        return out

    def _note(self, t: Any, tok: Token) -> str | None:
        if t.pos_ == "NOUN":
            g = t.morph.get("Gender")
            parts: list[str] = []
            if g and g[0] in _GENDER_NAME:
                parts.append(f"{_GENDER_NAME[g[0]]} noun ({_ARTICLE[g[0]]} {t.lemma_})")
            else:
                parts.append("noun")
            c, n = t.morph.get("Case"), t.morph.get("Number")
            if c and c[0] in _CASE:
                parts.append(_CASE[c[0]] + (" plural" if n and n[0] == "Plur" else ""))
            split = self._compound(t.text) if len(t.text) >= 8 else None
            if split:
                parts.append("compound: " + " + ".join(split))
            return ", ".join(parts)
        if t.pos_ in ("VERB", "AUX") and t.lemma_ and t.lemma_.lower() != t.text.lower():
            vf = t.morph.get("VerbForm")
            if vf and vf[0] == "Part":
                return f"past participle of {t.lemma_}"
            if vf and vf[0] == "Inf":
                return None
            p, n, tense = t.morph.get("Person"), t.morph.get("Number"), t.morph.get("Tense")
            mood = t.morph.get("Mood")
            if mood and mood[0] == "Imp":
                return f"imperative of {t.lemma_}"
            if p and p[0] in _PERSON_NUM:
                num = "plural" if n and n[0] == "Plur" else "singular"
                tn = "past" if tense and tense[0] == "Past" else "present"
                return f"{_PERSON_NUM[p[0]]} person {num} {tn} of {t.lemma_}"
        if t.pos_ in ("ADJ",) and t.lemma_.lower() != t.text.lower():
            return f"inflected form of {t.lemma_}"
        return None

    def _compound(self, word: str) -> list[str] | None:
        if self._splitter is None:
            from compound_split import char_split  # type: ignore[import-untyped]

            self._splitter = char_split
        try:
            res = self._splitter.split_compound(word)
        except (ValueError, IndexError, KeyError):
            return None
        if not res:
            return None
        score, left, right = res[0]
        if score < 0.5 or len(left) < 3 or len(right) < 3 or left == "-":
            return None
        return [left, right]

    def compound_parts(self, word: str) -> list[str] | None:
        """Recursive split (Hundefutterdose -> Hund + Futter + Dose), parts capitalised as nouns."""
        if len(word) < 8:
            return None
        split = self._compound(word)
        if not split:
            return None
        left, right = split
        out = [left]
        out += self.compound_parts(right) or [right]
        return [p[:1].upper() + p[1:] for p in out]

    # -- LanguagePack ------------------------------------------------------
    def reading(self, tok: Token) -> str | None:
        return tok.reading

    def inflection_note(self, tok: Token, help_lang: str) -> str | None:
        return tok.inflection

    def group(self, tokens: list[Token]) -> list[Token]:
        """Link separable verbs: verb + particle share the unit lemma (``anrufen``).

        Uses the parser's ``svp`` link when present; for tokens that lost it (e.g. after a JSON
        round-trip) nothing is grouped.
        """
        out = [t.model_copy() for t in tokens]
        for i, t in enumerate(tokens):
            head = getattr(t, "_svp_head", None)
            if head is None or head >= len(tokens) or head == i:
                continue
            if not getattr(tokens[head], "_is_verb", False):
                continue  # parser error (e.g. imperative tagged as noun): don't group
            verb, part = out[head], out[i]
            if verb.lemma.lower().startswith(part.surface.lower()):
                unit = verb.lemma  # lemmatizer already produced the prefixed lemma
            else:
                unit = part.surface.lower() + verb.lemma
            for x in (verb, part):
                x.lemma = unit
                x.inflection = f"separable verb {unit} ({unit[: len(part.surface)]}|{unit[len(part.surface) :]})"
        return out


def _lemma(t: Any) -> str:
    lem = t.lemma_ or t.text
    if lem == "--":
        return t.text
    return lem


PACK = GermanPack()
