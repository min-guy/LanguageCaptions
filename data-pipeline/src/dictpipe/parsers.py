"""Parsers for each source. All are generators of RawEntry and take a path (or file object)."""

from __future__ import annotations

import gzip
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import IO

from .model import RawEntry

XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
JMDICT_LANGS = {"eng": "en", "ger": "de", "rus": "ru"}
_MAX_SENSES = 15


def _open_bin(path: Path) -> IO[bytes]:
    if path.suffix == ".gz" or path.name.endswith((".gz", ".gz.part")) or ".gz." in path.name:
        return gzip.open(path, "rb")  # type: ignore[return-value]
    return path.open("rb")


# ---------------------------------------------------------------- JMdict / KANJIDIC2
def parse_jmdict(path: Path, limit: int | None = None) -> Iterator[RawEntry]:
    n = 0
    with _open_bin(path) as f:
        for _, el in ET.iterparse(f, events=("end",)):
            if el.tag != "entry":
                continue
            kebs = [(k.findtext("keb") or "", bool(k.findall("ke_pri"))) for k in el.findall("k_ele")]
            rebs = [(r.findtext("reb") or "", bool(r.findall("re_pri"))) for r in el.findall("r_ele")]
            kebs = [k for k in kebs if k[0]]
            rebs = [r for r in rebs if r[0]]
            if not rebs:
                el.clear()
                continue
            senses: list[tuple[str, str]] = []
            pos: str | None = None
            counts: dict[str, int] = {}
            for s in el.findall("sense"):
                p = [x.text or "" for x in s.findall("pos")]
                if p and pos is None:
                    pos = p[0].split(" (")[0]
                by_lang: dict[str, list[str]] = {}
                for g in s.findall("gloss"):
                    lang = JMDICT_LANGS.get(g.get(XML_LANG, "eng"))
                    if lang and g.text:
                        by_lang.setdefault(lang, []).append(g.text)
                for lang, gl in by_lang.items():
                    if counts.get(lang, 0) < _MAX_SENSES:
                        senses.append((lang, "; ".join(gl)))
                        counts[lang] = counts.get(lang, 0) + 1
            if senses:
                head = kebs[0][0] if kebs else rebs[0][0]
                yield RawEntry(
                    "ja", head, "jmdict", reading=rebs[0][0], pos=pos,
                    common=any(c for _, c in kebs + rebs),
                    forms=[k for k, _ in kebs[1:]] if kebs else [],
                    readings=[r for r, _ in rebs], senses=senses,
                )  # fmt: skip
                n += 1
                if limit and n >= limit:
                    return
            el.clear()


def parse_kanjidic2(path: Path, limit: int | None = None) -> Iterator[RawEntry]:
    n = 0
    with _open_bin(path) as f:
        for _, el in ET.iterparse(f, events=("end",)):
            if el.tag != "character":
                continue
            lit = el.findtext("literal")
            rm = el.find("reading_meaning")
            if lit and rm is not None:
                kun = [r.text or "" for r in rm.iter("reading") if r.get("r_type") == "ja_kun"]
                on = [r.text or "" for r in rm.iter("reading") if r.get("r_type") == "ja_on"]
                meanings = [m.text or "" for m in rm.iter("meaning") if m.get("m_lang") is None]
                readings = [r.replace(".", "").replace("-", "") for r in kun + on]
                if meanings:
                    yield RawEntry(
                        "ja", lit, "kanjidic2",
                        reading=readings[0] if readings else None, pos="kanji",
                        readings=readings, senses=[("en", "; ".join(meanings))],
                    )  # fmt: skip
                    n += 1
                    if limit and n >= limit:
                        return
            el.clear()


# ---------------------------------------------------------------- CC-CEDICT / HanDeDict
_PINYIN_TONES = {
    "a": "āáǎàa", "e": "ēéěèe", "i": "īíǐìi", "o": "ōóǒòo", "u": "ūúǔùu", "ü": "ǖǘǚǜü",
}  # fmt: skip
_CEDICT_RE = re.compile(r"^(\S+) (\S+) \[([^\]]*)\] /(.*)/\s*$")


def pinyin_marks(numeric: str) -> str:
    """'zhong1 guo2' -> 'zhōng guó'; 'lu:4' -> 'lǜ'."""

    def syl(m: re.Match[str]) -> str:
        s, tone = m.group(1).replace("u:", "ü").replace("v", "ü"), int(m.group(2))
        if tone in (0, 5):
            return s
        low = s.lower()
        idx = low.find("a")
        if idx < 0:
            idx = low.find("e")
        if idx < 0 and "ou" in low:
            idx = low.find("o")
        if idx < 0:
            idxs = [i for i, c in enumerate(low) if c in "aeiouü"]
            idx = idxs[-1] if idxs else -1
        if idx < 0:
            return s
        base = low[idx]
        mark = _PINYIN_TONES[base][tone - 1]
        return s[:idx] + (mark.upper() if s[idx].isupper() else mark) + s[idx + 1 :]

    return re.sub(r"([A-Za-z:ü]+?)([0-5])(?![0-9])", syl, numeric)


def _parse_cedict_lines(lines: Iterator[str], src: str, lang: str, limit: int | None
                        ) -> Iterator[RawEntry]:
    n = 0
    for line in lines:
        if line.startswith(("#", "﻿#")) or not line.strip():
            continue
        m = _CEDICT_RE.match(line)
        if not m:
            continue
        trad, simp, pin, defs = m.groups()
        glosses = [d.strip() for d in defs.split("/") if d.strip()]
        glosses = [g for g in glosses if not g.startswith(("see ", "variant of", "Variante von"))
                   or len(glosses) == 1]
        if not glosses:
            continue
        reading = pinyin_marks(pin)
        yield RawEntry(
            "zh", simp, src, reading=reading, forms=[trad] if trad != simp else [],
            readings=[reading], senses=[(lang, g) for g in glosses[:_MAX_SENSES]],
        )  # fmt: skip
        n += 1
        if limit and n >= limit:
            return


def parse_cedict(path: Path, limit: int | None = None) -> Iterator[RawEntry]:
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if n.endswith((".u8", ".txt")))
            text = io.TextIOWrapper(z.open(name), encoding="utf-8")
            yield from _parse_cedict_lines(iter(text), "cedict", "en", limit)
    else:
        with path.open(encoding="utf-8") as f:
            yield from _parse_cedict_lines(iter(f), "cedict", "en", limit)


def parse_handedict(path: Path, limit: int | None = None) -> Iterator[RawEntry]:
    with path.open(encoding="utf-8") as f:
        yield from _parse_cedict_lines(iter(f), "handedict", "de", limit)


# ---------------------------------------------------------------- frequency lists
def parse_freq(path: Path, limit: int | None = None) -> Iterator[tuple[str, int, int]]:
    """hermitdave format: 'word count' per line, descending. Yields (word, rank, count)."""
    rank = 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").rsplit(" ", 1)
            if len(parts) != 2 or not parts[1].isdigit():
                continue
            rank += 1
            yield parts[0], rank, int(parts[1])
            if limit and rank >= limit:
                return


# ---------------------------------------------------------------- pitch accent (Kanjium accents.txt)
def parse_pitch(path: Path, limit: int | None = None) -> Iterator[tuple[str, str, str]]:
    """Kanjium format: 'headword<TAB>reading<TAB>accents' (reading empty for kana words; accents like
    "0", "4,0" or "(副)0,(名)3"). Yields (headword, reading, "n[,m…]") with each position once, in order."""
    n = 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 3 or not parts[0]:
                continue
            nums = list(dict.fromkeys(re.findall(r"\d+", re.sub(r"\([^)]*\)", "", parts[2]))))
            if not nums:
                continue
            yield parts[0], parts[1] or parts[0], ",".join(nums)
            n += 1
            if limit and n >= limit:
                return


# ---------------------------------------------------------------- kaikki (wiktextract JSONL)
def iter_jsonl_gz(path: Path) -> Iterator[dict]:
    """Stream a (possibly truncated, as in sample prefix mode) .gz JSONL file."""
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    buf = b""
    with path.open("rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            try:
                data = dec.decompress(chunk)
            except zlib.error as e:  # truncated prefixes just end; an error means a corrupt download
                raise ValueError(f"{path.name} is corrupt ({e}); delete it and download again") from e
            buf += data
            *lines, buf = buf.split(b"\n")
            for ln in lines:
                if ln:
                    try:
                        yield json.loads(ln)
                    except ValueError:
                        continue
            if dec.eof:
                break


def iter_jsonl(path: Path) -> Iterator[dict]:
    if ".gz" in path.name:
        yield from iter_jsonl_gz(path)
        return
    with path.open(encoding="utf-8") as f:
        for ln in f:
            try:
                yield json.loads(ln)
            except ValueError:
                continue


_KANA_ONLY = re.compile(r"^[぀-ヿーー]+$")


def _kaikki_reading(lang: str, rec: dict) -> str | None:
    word = rec.get("word", "")
    forms = rec.get("forms") or []
    if lang == "ja":
        if _KANA_ONLY.match(word):
            return word
        for fm in forms:
            tags = fm.get("tags") or []
            if "hiragana" in tags or "kana" in tags:
                return fm.get("form")
        for fm in forms:  # ja edition: ruby / 'ruby' lists
            if fm.get("ruby"):
                return "".join(r[1] if len(r) > 1 else r[0] for r in fm["ruby"])
    elif lang == "zh":
        for s in rec.get("sounds") or []:
            if s.get("pinyin"):
                return s["pinyin"]
        for fm in forms:
            if "pinyin" in (fm.get("tags") or []):
                return fm.get("form")
    elif lang == "ru":  # 8F: stressed canonical form (ко́шка) as the reading
        for fm in forms:
            f = fm.get("form") or ""
            if "canonical" in (fm.get("tags") or []) and "\u0301" in f:
                return f
        for fm in forms:
            f = fm.get("form") or ""
            if "\u0301" in f and f.replace("\u0301", "") == word:
                return f
    elif lang == "vi":  # 8F: Hán-Việt characters (Sino-Vietnamese etymology / chữ Hán forms)
        m = _SINO_VI.search(rec.get("etymology_text") or "")
        if m:
            return m.group(1)
        han = [fm.get("form") for fm in forms if _HAN.fullmatch(fm.get("form") or "")]
        if han and len(han) <= 3 and len(han[0]) == len(word.split()):
            return han[0]
    return None


_SINO_VI = re.compile(r"Sino-Vietnamese word from ([\u3400-\u9fff\U00020000-\U0002ffff]+)")
_HAN = re.compile(r"[\u3400-\u9fff\U00020000-\U0002ffff]+")


def parse_kaikki(path: Path, edition: str, targets: set[str], *, only_target: str | None = None,
                 limit: int | None = None) -> Iterator[RawEntry]:
    """Edition `edition` = help language of the glosses. Drops senseless entries (A12.5 L2)."""
    n = 0
    for rec in iter_jsonl(path):
        lang = rec.get("lang_code")
        word = rec.get("word")
        if lang not in targets or not word or lang == edition:
            continue
        if only_target and lang != only_target:
            continue
        senses: list[tuple[str, str]] = []
        for s in rec.get("senses") or []:
            gl = s.get("glosses") or []
            gloss = (gl[-1] if gl else "").strip()
            if gloss and len(senses) < _MAX_SENSES:
                senses.append((edition, gloss))
        if not senses:
            continue
        reading = _kaikki_reading(lang, rec)
        yield RawEntry(
            lang, word, f"wikt:{edition}", reading=reading, pos=rec.get("pos"),
            readings=[reading] if reading else [], senses=senses,
        )  # fmt: skip
        n += 1
        if limit and n >= limit:
            return
