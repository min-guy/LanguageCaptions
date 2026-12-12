"""LanguagePack interface (PRODUCTION_PLAN A5.1)."""

from __future__ import annotations

import unicodedata
from abc import ABC, abstractmethod
from typing import Protocol, runtime_checkable

from app.contracts import Token


@runtime_checkable
class LanguagePack(Protocol):
    """Per-language tokenizer, lemmatizer, readings and inflection notes."""
    code: str

    def tokenize(self, text: str) -> list[Token]: ...
    def reading(self, tok: Token) -> str | None: ...
    def inflection_note(self, tok: Token, help_lang: str) -> str | None: ...
    def normalize(self, text: str) -> str: ...
    def group(self, tokens: list[Token]) -> list[Token]: ...  # multi-token units


class BaseLanguagePack(ABC):
    """Base class: NFC normalization and identity grouping by default."""

    code: str

    @abstractmethod
    def tokenize(self, text: str) -> list[Token]: ...

    def reading(self, tok: Token) -> str | None:
        return tok.reading

    def inflection_note(self, tok: Token, help_lang: str) -> str | None:
        return None

    def compound_parts(self, word: str) -> list[str] | None:
        """Parts of a compound word to look up when the whole word has no dictionary entry."""
        return None

    def normalize(self, text: str) -> str:
        return unicodedata.normalize("NFC", text)

    def group(self, tokens: list[Token]) -> list[Token]:
        return tokens
