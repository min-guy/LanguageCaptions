from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RawEntry:
    lang: str
    headword: str
    src: str
    reading: str | None = None
    pos: str | None = None
    common: bool = False
    forms: list[str] = field(default_factory=list)  # alternate written forms
    readings: list[str] = field(default_factory=list)  # all readings (incl. `reading`)
    senses: list[tuple[str, str]] = field(default_factory=list)  # (help_lang, gloss)
