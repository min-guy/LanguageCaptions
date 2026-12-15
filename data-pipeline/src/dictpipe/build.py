"""Build dict.db from raw source files."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from . import parsers
from .model import RawEntry
from .norm import key_norm, reading_norm
from .schema import DDL, FTS, INDEXES, SCHEMA_VERSION
from .sources import Source


class Builder:
    def __init__(self, out: Path):
        self.out = out
        self.tmp = out.with_name(out.name + ".building")
        self.tmp.parent.mkdir(parents=True, exist_ok=True)
        for p in (self.tmp, Path(str(self.tmp) + "-journal")):
            p.unlink(missing_ok=True)
        self.db = sqlite3.connect(self.tmp)
        self.db.execute("PRAGMA journal_mode=OFF")
        self.db.execute("PRAGMA synchronous=OFF")
        self.db.executescript(DDL)
        self.next_id = 1
        self.sense_id = 1
        self.sources_used: list[dict[str, object]] = []

    def add(self, entries: Iterable[RawEntry], batch: int = 20000) -> int:
        ents: list[tuple] = []
        senses: list[tuple] = []
        keys: set[tuple] = set()
        n = 0

        def flush() -> None:
            self.db.executemany("INSERT INTO dict_entry VALUES(?,?,?,?,?,?,?,?,?)", ents)
            self.db.executemany("INSERT INTO dict_sense VALUES(?,?,?,?,?,?)", senses)
            self.db.executemany("INSERT OR IGNORE INTO dict_key VALUES(?,?,?,?)", sorted(keys))
            ents.clear(), senses.clear(), keys.clear()

        for e in entries:
            if not e.senses:
                continue
            eid = self.next_id
            self.next_id += 1
            rn = reading_norm(e.lang, e.reading)
            ents.append((eid, e.lang, e.headword, e.reading, rn, e.pos, int(e.common), None, e.src))
            counters: dict[str, int] = {}
            for help_lang, gloss in e.senses:
                o = counters[help_lang] = counters.get(help_lang, 0) + 1
                senses.append((self.sense_id, eid, help_lang, o, gloss, e.src))
                self.sense_id += 1
            keys.add((e.lang, key_norm(e.headword), eid, 0))
            for f in e.forms:
                keys.add((e.lang, key_norm(f), eid, 1))
            for r in {reading_norm(e.lang, x) for x in e.readings} | {rn}:
                if r:
                    keys.add((e.lang, r, eid, 2))
            n += 1
            if len(ents) >= batch:
                flush()
        flush()
        return n

    def add_freq(self, lang: str, rows: Iterable[tuple[str, int, int]]) -> int:
        data = [(lang, w, r, c) for w, r, c in rows]
        self.db.executemany("INSERT OR IGNORE INTO dict_freq VALUES(?,?,?,?)", data)
        return len(data)

    def add_pitch(self, rows: Iterable[tuple[str, str, str]]) -> int:
        return add_pitch(self.db, rows)

    def finish(self, meta: dict[str, object]) -> Path:
        db = self.db
        db.executescript(INDEXES)
        # frequency rank: headword first, then alternate forms
        db.execute("""UPDATE dict_entry SET freq_rank = (SELECT rank FROM dict_freq f
                      WHERE f.lang = dict_entry.lang AND f.word = dict_entry.headword)""")
        db.execute("""UPDATE dict_entry SET freq_rank = (
                        SELECT MIN(f.rank) FROM dict_key k JOIN dict_freq f
                          ON f.lang = k.lang AND f.word = k.key
                        WHERE k.entry_id = dict_entry.id AND k.kind = 1)
                      WHERE freq_rank IS NULL""")
        db.executescript(FTS)
        db.execute("""INSERT INTO dict_fts(headword, reading, glosses, entry_id, lang, help_langs)
            SELECT e.headword, COALESCE(e.reading, ''),
                   (SELECT group_concat(gloss, ' | ') FROM dict_sense s WHERE s.entry_id = e.id),
                   e.id, e.lang,
                   (SELECT group_concat(DISTINCT help_lang) FROM dict_sense s WHERE s.entry_id = e.id)
            FROM dict_entry e ORDER BY e.id""")
        cov = coverage(db)
        meta = {**meta, "schema_version": SCHEMA_VERSION, "coverage": cov}
        db.executemany("INSERT INTO dict_meta VALUES(?,?)",
                       [(k, v if isinstance(v, str) else json.dumps(v, sort_keys=True))
                        for k, v in sorted(meta.items())])
        db.commit()
        db.execute("ANALYZE")
        db.execute("INSERT INTO dict_fts(dict_fts) VALUES('optimize')")
        db.commit()
        db.execute("VACUUM")
        db.close()
        self.tmp.replace(self.out)
        return self.out


def add_pitch(db: sqlite3.Connection, rows: Iterable[tuple[str, str, str]]) -> int:
    """Fill dict_pitch (created if missing, so it also works on an existing dict.db)."""
    db.execute("""CREATE TABLE IF NOT EXISTS dict_pitch(headword TEXT NOT NULL, reading TEXT NOT NULL,
                  accents TEXT NOT NULL, PRIMARY KEY(headword, reading)) WITHOUT ROWID""")
    data = list(rows)
    db.executemany("INSERT OR REPLACE INTO dict_pitch VALUES(?,?,?)", data)
    return len(data)


def coverage(db: sqlite3.Connection) -> dict[str, dict[str, int]]:
    """Entries per (target, help) pair, split by chain step (A12.5 L2 coverage report)."""
    out: dict[str, dict[str, int]] = {}
    rows = db.execute("""SELECT e.lang, s.help_lang, e.src LIKE 'wikt:%', COUNT(DISTINCT e.id)
                         FROM dict_entry e JOIN dict_sense s ON s.entry_id = e.id
                         GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""")
    for lang, help_lang, is_wikt, n in rows:
        d = out.setdefault(f"{lang}->{help_lang}", {})
        d["wiktionary" if is_wikt else "dict"] = n
    return out


def build(
    out: Path,
    paths: dict[str, Path],
    *,
    sources: list[Source],
    targets: list[str],
    limit: int | None = None,
    log: Callable[[str], None] = print,
) -> Path:
    """`paths` maps Source.id -> local file. Missing ids are skipped (reported)."""
    b = Builder(out)
    t0 = time.time()
    tset = set(targets)
    sizes: dict[str, int] = {}
    for s in sources:
        p = paths.get(s.id)
        if p is None:
            log(f"skip {s.id}: no file")
            continue
        t = time.time()
        if s.kind == "pitch":
            if s.lang in tset:
                sizes[s.id] = b.add_pitch(parsers.parse_pitch(p))
            continue
        if s.kind == "freq":
            if s.lang in tset:
                sizes[s.id] = b.add_freq(s.lang, parsers.parse_freq(p))
            continue
        gen: Iterator[RawEntry]
        if s.kind == "jmdict":
            if "ja" not in tset:
                continue
            gen = parsers.parse_jmdict(p, limit)
        elif s.kind == "kanjidic2":
            if "ja" not in tset:
                continue
            gen = parsers.parse_kanjidic2(p, limit)
        elif s.kind == "cedict":
            if "zh" not in tset:
                continue
            gen = parsers.parse_cedict(p, limit)
        elif s.kind == "handedict":
            if "zh" not in tset:
                continue
            gen = parsers.parse_handedict(p, limit)
        elif s.kind == "kaikki":
            only = s.id.rsplit("-", 1)[1] if s.flavor == "en-lang" else None
            gen = parsers.parse_kaikki(p, s.lang or "en", tset, only_target=only, limit=limit)
        else:
            continue
        sizes[s.id] = b.add(gen)
        log(f"{s.id}: {sizes[s.id]} entries in {time.time() - t:.1f}s")
    meta: dict[str, object] = {"targets": targets, "limit": limit or 0, "source_entries": sizes}
    res = b.finish(meta)
    log(f"built {res} ({res.stat().st_size / 1e6:.1f} MB) in {time.time() - t0:.1f}s")
    return res
