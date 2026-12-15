"""Read-only dictionary service over dict.db: chain step 1 (bilingual) and 2 (Wiktionary)."""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from app.contracts import DictEntry, DictSense

from .normalize import key_norm, reading_norm, strip_tones

SUPPORTED_SCHEMA = 1
_DICT_SRCS = ("jmdict", "kanjidic2", "cedict", "handedict")
_MAX_ENTRIES = 6
_MAX_SENSES = 8


_KANA_ONLY = re.compile(r"[\u3040-\u30ffー]+")


def default_db_path() -> Path:
    """Location of dict.db (env override, else the app data folder)."""
    env = os.environ.get("LLA_DICT_DB")
    if env:
        return Path(env).expanduser()
    from app.store.paths import data_dir

    return data_dir() / "dict.db"


@dataclass
class LookupHit:
    """One dictionary match with its senses."""
    entries: list[DictEntry] = field(default_factory=list)
    source_chain: list[str] = field(default_factory=list)  # LookupSource values: dict, wiktionary
    help_lang: str = ""
    pivot_entries: list[DictEntry] = field(default_factory=list)  # English glosses, for step 3

    @property
    def found(self) -> bool:
        return bool(self.entries)


class DictionaryUnavailable(RuntimeError):
    """dict.db is missing or unreadable."""


class DictionaryService:
    """Read-only access to the offline dictionary (dict.db)."""
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else default_db_path()
        self._local = threading.local()
        self.available = self.path.is_file()
        if self.available:
            self._conn()  # validate early

    # -- connection (one read-only connection per thread) --
    def _conn(self) -> sqlite3.Connection:
        c: sqlite3.Connection | None = getattr(self._local, "c", None)
        if c is None:
            if not self.path.is_file():
                raise DictionaryUnavailable(f"dict.db not found at {self.path}")
            c = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)
            c.execute("PRAGMA query_only=ON")
            c.execute("PRAGMA mmap_size=268435456")
            row = c.execute("SELECT value FROM dict_meta WHERE key='schema_version'").fetchone()
            if not row or int(row[0]) != SUPPORTED_SCHEMA:
                raise DictionaryUnavailable(f"unsupported dict.db schema {row}")
            self._local.c = c
        return c

    def meta(self) -> dict[str, str]:
        return dict(self._conn().execute("SELECT key, value FROM dict_meta"))

    # -- lookup --
    def lookup(
        self,
        lang: str,
        lemma: str,
        help_lang: str,
        *,
        reading: str | None = None,
        surface: str | None = None,
    ) -> LookupHit:
        """Chain steps 1-2 for `lemma` (falling back to `surface`) in `lang`, glossed in `help_lang`."""
        hit = LookupHit(help_lang=help_lang)
        if not self.available:
            return hit
        c = self._conn()
        ids = self._candidates(c, lang, lemma, surface, reading)
        if not ids:
            return hit
        entries = self._load(c, ids)  # list of (row, {help_lang: [gloss...]})
        step1 = self._pick(entries, help_lang, wikt=False)
        if step1:
            hit.entries, hit.source_chain = self._with_pitch(lang, step1), ["dict"]
            return hit
        step2 = self._pick(entries, help_lang, wikt=True)
        if step2:
            hit.entries, hit.source_chain = self._with_pitch(lang, step2), ["wiktionary"]
            return hit
        if help_lang != "en":  # nothing in the help language: hand English glosses to step 3
            hit.pivot_entries = self._pick(entries, "en", wikt=False) or self._pick(
                entries, "en", wikt=True
            )
        return hit

    def search(self, query: str, lang: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        """FTS5 search over headwords, readings and glosses."""
        if not self.available:
            return []
        q = '"' + query.replace('"', '""') + '"'
        sql = "SELECT entry_id, lang, headword, reading, glosses FROM dict_fts WHERE dict_fts MATCH ?"
        args: list[Any] = [q]
        if lang:
            sql += " AND lang = ?"
            args.append(lang)
        sql += " ORDER BY rank LIMIT ?"
        args.append(limit)
        cols = ("entry_id", "lang", "headword", "reading", "glosses")
        return [dict(zip(cols, r, strict=True)) for r in self._conn().execute(sql, args)]

    # -- internals --
    def _candidates(
        self, c: sqlite3.Connection, lang: str, lemma: str, surface: str | None, reading: str | None
    ) -> list[int]:
        keys = [key_norm(lemma)]
        if surface and key_norm(surface) not in keys:
            keys.append(key_norm(surface))
        qmarks = ",".join("?" * len(keys))
        rows = c.execute(
            f"SELECT k.entry_id, MIN(k.kind) FROM dict_key k WHERE k.lang=? AND k.key IN ({qmarks})"
            " AND k.kind IN (0,1) GROUP BY k.entry_id",
            [lang, *keys],
        ).fetchall()
        kana_only = lang == "ja" and bool(_KANA_ONLY.fullmatch(surface or lemma))
        if not rows or kana_only:  # kana-only / reading-only lookups (ラーメン is also written 拉麺)
            rk = reading_norm(lang, lemma)
            if rk:
                have = {r[0] for r in rows}
                rows = [*rows, *(r for r in c.execute(
                    "SELECT entry_id, 2 FROM dict_key WHERE lang=? AND key=? AND kind=2",
                    (lang, rk),
                ).fetchall() if r[0] not in have)]
        if not rows:
            return []
        kind = {r[0]: r[1] for r in rows}
        ids = list(kind)
        info = {
            r[0]: r
            for r in c.execute(
                f"SELECT id, reading_norm, common, freq_rank FROM dict_entry WHERE id IN "
                f"({','.join('?' * len(ids))})",
                ids,
            )
        }
        want = reading_norm(lang, reading) if reading else None

        def rank(i: int) -> tuple[int, int, int, int, int]:
            _, rn, common, freq = info[i]
            if want is None:
                rmatch = 1
            elif rn == want:
                rmatch = 0
            elif rn and strip_tones(rn) == strip_tones(want):
                rmatch = 1
            else:
                rmatch = 2
            if kana_only:  # a kana word: the common word with that reading beats a rare exact spelling
                return (rmatch, -common, kind[i], freq if freq is not None else 10**9, i)
            return (rmatch, kind[i], -common, freq if freq is not None else 10**9, i)

        return sorted(ids, key=rank)

    def stamp(self) -> str:
        """Changes when dict.db is rebuilt."""
        st = self.path.stat()
        return f"{st.st_size}:{st.st_mtime_ns}"

    def freq_list(self, lang: str) -> list[tuple[str, int]]:
        """The language's word frequency list as (word, rank)."""
        if not self.available:
            return []
        return [(w, int(r)) for w, r in self._conn().execute(
            "SELECT word, rank FROM dict_freq WHERE lang=?", (lang,))]

    def pitch(self, headword: str, reading: str | None = None) -> list[int] | None:
        """Japanese pitch accent (downstep morae) of a word, if dict.db has the Kanjium table
        (`dictpipe build`, or `dictpipe add-pitch` for an existing dict.db)."""
        if not self.available:
            return None
        c = self._conn()
        if getattr(self._local, "has_pitch", None) is None:
            self._local.has_pitch = c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dict_pitch'").fetchone() is not None
        if not self._local.has_pitch:
            return None
        row = c.execute("SELECT accents FROM dict_pitch WHERE headword=? AND reading=?",
                        (headword, _hira(reading or headword))).fetchone()
        if row is None and reading:  # a kana spelling of the word
            row = c.execute("SELECT accents FROM dict_pitch WHERE headword=? AND reading=?",
                            (reading, reading)).fetchone()
        return [int(x) for x in row[0].split(",") if x.isdigit()] if row else None

    def _with_pitch(self, lang: str, entries: list[DictEntry]) -> list[DictEntry]:
        if lang != "ja":
            return entries
        for e in entries:
            p = self.pitch(e.lemma, e.reading)
            if p:
                e.pitch = p
        return entries

    def _load(self, c: sqlite3.Connection, ids: list[int]) -> list[tuple[Any, dict[str, list[tuple[str, str]]]]]:
        ids = ids[:40]
        qm = ",".join("?" * len(ids))
        rows = {
            r[0]: r
            for r in c.execute(
                f"SELECT id, headword, reading, pos, freq_rank, src FROM dict_entry WHERE id IN ({qm})",
                ids,
            )
        }
        senses: dict[int, dict[str, list[tuple[str, str]]]] = {}
        for eid, hl, gloss, src in c.execute(
            f"SELECT entry_id, help_lang, gloss, src FROM dict_sense WHERE entry_id IN ({qm}) "
            "ORDER BY entry_id, help_lang, ord",
            ids,
        ):
            senses.setdefault(eid, {}).setdefault(hl, []).append((gloss, src))
        return [(rows[i], senses.get(i, {})) for i in ids if i in rows]

    @staticmethod
    def _pick(entries: list[Any], help_lang: str, *, wikt: bool) -> list[DictEntry]:
        out: list[DictEntry] = []
        for row, by_lang in entries:
            src = row[5]
            if src.startswith("wikt:") != wikt:
                continue
            gl = by_lang.get(help_lang)
            if not gl:
                continue
            out.append(
                DictEntry(
                    lemma=row[1],
                    reading=row[2] or None,
                    pos=row[3] or None,
                    freqRank=row[4],
                    senses=[
                        DictSense(gloss=g, glossLang=cast(Any, help_lang), source=s)
                        for g, s in gl[:_MAX_SENSES]
                    ],
                )
            )
            if len(out) >= _MAX_ENTRIES:
                break
        return out


def _hira(s: str) -> str:
    """Katakana → hiragana (Kanjium readings are hiragana; loanwords are written in katakana)."""
    return "".join(chr(ord(ch) - 0x60) if "ァ" <= ch <= "ヶ" else ch for ch in s)
