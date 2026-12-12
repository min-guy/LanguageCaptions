"""Korean language pack (kiwipiepy morphemes, Revised Romanization readings).

`tokenize` returns morphemes (stem, ending, particle ...). A syllable shared by a stem and a
contracted ending (했 = 하 + 었) appears in both tokens with the same span. `group` merges
stem + endings (+ auxiliary verbs, 하다-verbs) into learner-facing units.
"""

from __future__ import annotations

import re
import unicodedata
from functools import cached_property
from typing import Any

from app.contracts import Token

from ..base import BaseLanguagePack
from .romanize import romanize

_TAIL_JAMO = "ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"
_TAIL_MAP = {0x11A8 + i: c for i, c in enumerate(_TAIL_JAMO)}


def _compat(s: str) -> str:
    """Conjoining final jamo (as Kiwi emits for ㄹ/ㅂ endings) -> compatibility jamo."""
    return s.translate(_TAIL_MAP)


_POS = {
    "NNG": "noun", "NNB": "noun", "NNP": "propn", "NP": "pron", "NR": "num", "SN": "num",
    "VV": "verb", "VX": "verb", "VA": "adj", "VCP": "aux", "VCN": "aux",
    "MM": "det", "MAG": "adv", "MAJ": "conj", "IC": "interj",
    "XPN": "prefix", "XSN": "suffix", "XSV": "suffix", "XSA": "suffix", "XR": "noun",
    "SL": "noun", "SH": "noun",
    "SF": "punct", "SP": "punct", "SS": "punct", "SE": "punct", "SO": "punct", "SW": "punct",
}
_PUNCT_TAGS = {"SF", "SP", "SS", "SE", "SO", "SW"}
_JAMO_ONLY = re.compile(r"[\u3131-\u318e]+")
_VERBAL = {"VV", "VA", "VX", "VCP", "VCN", "XSV", "XSA"}

_EP_LABELS = {
    "시": "honorific", "으시": "honorific", "었": "past", "았": "past", "였": "past",
    "었었": "past perfect", "았었": "past perfect", "겠": "future/conjecture",
    "더": "retrospective",
}
_EC_LABELS = {
    "고": "and / then (-go)", "어서": "because / so (-eoseo)", "아서": "because / so (-aseo)",
    "니까": "because (-nikka)", "으니까": "because (-nikka)", "면": "if (-myeon)",
    "으면": "if (-myeon)", "지만": "but (-jiman)", "는데": "background / but (-neunde)",
    "ㄴ데": "background / but (-neunde)", "은데": "background / but (-neunde)",
    "려고": "intend to (-ryeogo)", "으려고": "intend to (-ryeogo)", "게": "adverbial (-ge)",
    "지": "-ji (negation / confirmation)", "러": "in order to (-reo)", "으러": "in order to (-reo)",
    "도록": "so that (-dorok)", "자": "as soon as (-ja)", "며": "while / and (-myeo)",
    "면서": "while (-myeonseo)", "으면서": "while (-myeonseo)", "다가": "while doing (-daga)",
    "아": "connective (-a/eo)", "어": "connective (-a/eo)", "ㄹ까": "I wonder (-lkka)",
}
_ETM = {"ㄴ", "은", "는", "ㄹ", "을", "던"}
_ETN = {"기", "ㅁ", "음"}
_FORMAL = ("니다", "니까", "시오", "시다", "ㅂ니", "습니")
_PLAIN = {"다", "ㄴ다", "는다", "냐", "니", "라", "어라", "아라", "자", "ㄹ라", "는가", "ㄴ가"}
_CASUAL = {"어", "아", "야", "지", "네", "군", "구나", "ㄹ게", "ㄹ까", "ㄹ래", "거든", "잖아",
           "는데", "ㄴ데", "ㄹ걸", "더라", "래", "ㄹ텐데", "나", "ㄹ지"}


def _ef_label(form: str) -> str | None:
    f = _compat(form)
    if f.endswith(_FORMAL):
        return "formal polite (hapsyo-che)"
    if f.endswith("요"):
        return "polite informal (haeyo-che)"
    if f in _PLAIN:
        return "plain (haera-che)"
    if f in _CASUAL:
        return "casual / intimate (haeche, banmal)"
    return None


def _label(form: str, tag: str) -> str | None:
    f = _compat(form)
    if tag == "EP":
        return _EP_LABELS.get(f)
    if tag == "EF":
        return _ef_label(f)
    if tag == "EC":
        return _EC_LABELS.get(f)
    if tag == "ETM":
        return "modifier (adnominal)" if f in _ETM else None
    if tag == "ETN":
        return "nominalizer" if f in _ETN else None
    return None


def _fill(tokens: list[Token]) -> str:
    """Rebuild the source text from tokens (gaps are whitespace)."""
    size = max((t.end for t in tokens), default=0)
    buf = [" "] * size
    for t in tokens:
        for i, ch in enumerate(t.surface):
            if t.start + i < size and buf[t.start + i] == " ":
                buf[t.start + i] = ch
    return "".join(buf)


class KoreanPack(BaseLanguagePack):
    """Korean: Kiwi morphemes grouped into words, particles and endings noted."""
    code = "ko"

    @cached_property
    def _kiwi(self) -> Any:
        from kiwipiepy import Kiwi  # type: ignore[import-untyped]

        return Kiwi()

    # -- tokenize --------------------------------------------------------------------------
    def _analyze(self, text: str) -> list[tuple[str, str, int, int]]:
        """(form, tag, start, end) with spans clipped so partly shared syllables do not overlap."""
        out: list[tuple[str, str, int, int]] = []
        prev_end = 0
        for m in self._kiwi.tokenize(text):
            start, end = m.start, m.start + m.len
            if start < prev_end and end > prev_end:
                start = prev_end  # ending sharing the stem's last syllable keeps only its tail
            out.append((m.form, m.tag.split("-")[0], start, end))
            prev_end = max(prev_end, end)
        return out

    def tokenize(self, text: str) -> list[Token]:
        toks: list[Token] = []
        for form, tag, start, end in self._analyze(text):
            surface = text[start:end]
            if not surface.strip():
                continue
            lemma = _compat(form)
            if tag in ("VV", "VA", "VX", "XSV", "XSA", "VCP", "VCN"):
                lemma += "다"
            is_punct = tag in _PUNCT_TAGS
            bound = tag.startswith("E")
            if tag.startswith("J"):
                pos = "part"
            elif bound:
                pos = "aux"
            else:
                pos = _POS.get(tag, "x")
            if is_punct:
                lemma = surface
            if _JAMO_ONLY.fullmatch(surface):  # ㅋㅋㅋ, ㅎㅎ, ㅠㅠ
                toks.append(Token(surface=surface, lemma=surface, pos="interj", start=start,
                                  end=end, isWord=False))
                continue
            toks.append(
                Token(
                    surface=surface,
                    lemma=lemma if not is_punct else surface,
                    reading=romanize(surface) if (not is_punct and _has_hangul(surface)) else None,
                    pos=pos,
                    start=start,
                    end=end,
                    isWord=not is_punct and not bound and tag not in ("SO", "SW")
                    and not _JAMO_ONLY.fullmatch(lemma),
                    inflection=_label(form, tag) if bound else None,
                )
            )
        return toks

    def reading(self, tok: Token) -> str | None:
        return tok.reading

    def normalize(self, text: str) -> str:
        text = unicodedata.normalize("NFKC", text)
        text = re.sub(r"^\s*[-－‐―]\s*", "", text, flags=re.MULTILINE)
        text = re.sub(r"[ \t]+", " ", text)
        return text.strip()

    def inflection_note(self, tok: Token, help_lang: str) -> str | None:
        if not tok.inflection:
            return None
        # English only for now; other help languages fall back to it.
        if tok.pos in ("verb", "adj", "aux") and tok.lemma != tok.surface and tok.isWord:
            return f"{tok.surface} = {tok.lemma} ({tok.inflection})"
        return tok.inflection

    # -- group ------------------------------------------------------------------------------
    def group(self, tokens: list[Token]) -> list[Token]:
        """Merge verb/adjective stems with their endings, auxiliary verbs and 하다 suffixes."""
        if len(tokens) < 2:
            return tokens
        text = _fill(tokens)
        tags = self._tags_for(tokens, text)
        out: list[Token] = []
        i = 0
        n = len(tokens)
        while i < n:
            t, tag = tokens[i], tags[i]
            is_head = tag in _VERBAL or (
                tag in ("NNG", "XR", "NNP", "SL") and i + 1 < n and tags[i + 1] in ("XSV", "XSA")
            )
            if not is_head or tag in ("XSV", "XSA") and not t.isWord:
                out.append(t)
                i += 1
                continue
            j = i + 1
            while j < n and _continues(tags[j - 1], tags[j], tokens[j - 1], tokens[j], text):
                j += 1
            out.append(self._merge(tokens[i:j], tags[i:j], text))
            i = j
        return out

    def _tags_for(self, tokens: list[Token], text: str) -> list[str]:
        """Recover Kiwi tags by re-analysing the rebuilt text (same order as `tokenize`)."""
        analysis = [a for a in self._analyze(text) if text[a[2] : a[3]].strip()]
        if len(analysis) == len(tokens) and all(
            a[2] == t.start and a[3] == t.end for a, t in zip(analysis, tokens, strict=True)
        ):
            return [a[1] for a in analysis]
        return [_guess_tag(t) for t in tokens]

    def _merge(self, members: list[Token], tags: list[str], text: str) -> Token:
        if len(members) == 1:
            return members[0]
        start = members[0].start
        end = max(m.end for m in members)
        surface = text[start:end]
        labels: list[str] = []
        lemma = members[0].lemma
        k = 0
        if tags[0] in ("NNG", "XR", "NNP", "SL") and len(members) > 1 and tags[1] in ("XSV", "XSA"):
            lemma = members[0].lemma + members[1].lemma  # 공부 + 하다 -> 공부하다
            k = 2
        elif tags[0] in ("NNG", "XR", "NNP", "SL"):
            k = 1
        else:
            k = 1
        for m, tag in zip(members[k:], tags[k:], strict=True):
            if m.inflection and m.inflection not in labels:
                labels.append(m.inflection)
            elif tag == "VX" and m.lemma in _VX_LABELS:
                labels.append(_VX_LABELS[m.lemma])
        first_word = members[0]
        return first_word.model_copy(
            update={
                "surface": surface,
                "lemma": lemma,
                "reading": romanize(surface),
                "end": end,
                "pos": "adj" if tags[0] == "VA" else ("verb" if tags[0] != "VCP" else "aux"),
                "isWord": True,
                "inflection": " + ".join(labels) if labels else None,
            }
        )


_VX_LABELS = {
    "싶다": "want to", "있다": "ongoing / state", "보다": "try doing", "주다": "do for someone",
    "버리다": "completely / regret", "놓다": "do in advance", "두다": "do in advance",
    "않다": "negative (-지 않다)", "말다": "don't (-지 말다)", "못하다": "cannot",
    "가다": "continuing", "오다": "coming to", "되다": "become", "하다": "do / make",
    "계시다": "honorific ongoing", "드리다": "humble: do for someone",
    "수": "possibility", "지다": "become",
}


def _has_hangul(s: str) -> bool:
    return any("가" <= c <= "힣" for c in s)


def _guess_tag(t: Token) -> str:
    if t.pos == "part":
        return "JX"
    if t.pos == "aux" and not t.isWord:
        return "EF"
    return {"verb": "VV", "adj": "VA", "noun": "NNG", "propn": "NNP", "punct": "SP"}.get(t.pos, "XR")


def _continues(prev_tag: str, tag: str, prev: Token, cur: Token, text: str) -> bool:
    adjacent = cur.start <= prev.end
    if tag.startswith("E"):
        # Endings follow their stem directly; after ETM/ETN/EF the word is finished.
        return adjacent and prev_tag in _VERBAL | {"EP", "EC"} - {"EF"} and prev_tag != "EF"
    if tag in ("XSV", "XSA"):
        return adjacent and prev_tag not in ("EF", "ETM", "ETN")
    if tag in ("VX", "VCP"):
        gap = text[prev.end : cur.start]
        return prev_tag == "EC" and (adjacent or gap.strip() == "") and bool(prev.surface)
    return False


PACK = KoreanPack()
