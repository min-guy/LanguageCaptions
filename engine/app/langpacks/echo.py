"""Echo language pack for tests: whitespace tokenization, no linguistics."""

from __future__ import annotations

import re

from app.contracts import Token

from .base import BaseLanguagePack


class EchoLanguagePack(BaseLanguagePack):
    """Fallback pack: whitespace tokens, surface = lemma."""
    code = "echo"

    def tokenize(self, text: str) -> list[Token]:
        text = self.normalize(text)
        return [
            Token(
                surface=m.group(),
                lemma=m.group().lower(),
                pos="X",
                isWord=True,
                start=m.start(),
                end=m.end(),
            )
            for m in re.finditer(r"\S+", text)
        ]
