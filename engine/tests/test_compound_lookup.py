"""A German compound missing from the dictionary is explained through its parts."""

from __future__ import annotations

from types import SimpleNamespace
from typing import ClassVar

from app.contracts import DictEntry, DictSense
from app.dictionary import resolve
from app.dictionary.service import LookupHit
from app.langpacks.base import BaseLanguagePack


class _Pack(BaseLanguagePack):
    def tokenize(self, text):  # pragma: no cover - not used
        return []

    def compound_parts(self, word):
        return ["Strom", "Rechnung"] if word == "Stromrechnung" else None


class _Dict:
    GLOSS: ClassVar[dict[str, str]] = {"Strom": "electricity", "Rechnung": "bill"}

    def lookup(self, lang, lemma, help_lang, *, reading=None, surface=None):
        g = self.GLOSS.get(lemma)
        hit = LookupHit(help_lang=help_lang)
        if g:
            hit.entries = [DictEntry(lemma=lemma, senses=[DictSense(gloss=g, glossLang="en", source="wiktionary")])]
        return hit


def _ctx():
    return SimpleNamespace(extras={"dictionary": _Dict()})


def test_compound_glossed_from_parts(monkeypatch):
    monkeypatch.setattr(resolve, "get_dictionary", lambda ctx: ctx.extras["dictionary"])
    entries, chain = resolve.compound_entries(_ctx(), _Pack(), "de", "Stromrechnung", "en")
    assert chain == ["compound"]
    assert entries[0].senses[0].gloss == "Strom: electricity + Rechnung: bill"


def test_no_gloss_when_a_part_is_unknown(monkeypatch):
    monkeypatch.setattr(resolve, "get_dictionary", lambda ctx: ctx.extras["dictionary"])
    _Dict.GLOSS.pop("Rechnung")
    try:
        assert resolve.compound_entries(_ctx(), _Pack(), "de", "Stromrechnung", "en") == ([], [])
    finally:
        _Dict.GLOSS["Rechnung"] = "bill"
    assert resolve.compound_entries(_ctx(), _Pack(), "de", "Hund", "en") == ([], [])
