"""Pinned source registry.

URLs are fixed here; sha256 values are recorded in `sources.lock.json` the first time a file is
downloaded (trust-on-first-use) and verified afterwards. Upstream files rotate (JMdict is rebuilt
daily), so a mismatch on a fresh download is an error unless `--update-lock` is given; a cached raw
file that matches the lock never needs the network.

KRDict (L1, PRODUCTION_PLAN A12.5): the official data is only reachable through the Open API
(free key, 50k req/day); no bulk dump and no clear reuse licence was found, so it is NOT part of
the default build. Korean coverage comes from the kaikki.org Wiktionary editions instead (en/ja/
de/ru/zh/vi/ko). A resumable, rate-limited KRDict crawler can be added later behind an API key.
"""

from __future__ import annotations

from dataclasses import dataclass

TARGET_LANGS = ["ja", "ko", "zh", "vi", "de", "ru", "en"]
HELP_LANGS = ["en", "de", "ru", "ja", "ko", "zh", "vi"]

EDRDG = "https://www.edrdg.org"
KAIKKI = "https://kaikki.org"
KANJIUM_ACCENTS = "https://raw.githubusercontent.com/mifunetoshiro/kanjium/master/data/source_files/raw/accents.txt"
FREQ = "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018"

# kaikki English-edition per-language file names
_EN_EDITION_NAME = {
    "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "vi": "Vietnamese",
    "de": "German", "ru": "Russian", "en": "English",
}  # fmt: skip
_FREQ_FILE = {  # hermitdave: ja only has the _full list; zh is published as zh_cn
    "ja": "ja/ja_full.txt", "ko": "ko/ko_50k.txt", "zh": "zh_cn/zh_cn_50k.txt",
    "vi": "vi/vi_50k.txt", "de": "de/de_50k.txt", "ru": "ru/ru_50k.txt", "en": "en/en_50k.txt",
}  # fmt: skip


@dataclass(frozen=True)
class Source:
    id: str
    url: str
    filename: str
    kind: str  # jmdict | kanjidic2 | cedict | handedict | freq | pitch | kaikki
    license: str
    lang: str | None = None  # freq: language; kaikki: edition (help) language
    # kaikki: "edition" = <ed>-extract (all languages, glosses in <ed>); "en-lang" = English edition
    # per target language (lang = the target language).
    flavor: str = ""
    approx_mb: int = 0  # compressed size, for the user's information

    @property
    def streamed(self) -> bool:
        """Huge files that sample mode only fetches a prefix of."""
        return self.kind == "kaikki"


def static_sources() -> list[Source]:
    out = [
        Source("jmdict", f"{EDRDG}/pub/Nihongo/JMdict.gz", "JMdict.gz", "jmdict",
               "CC BY-SA 4.0 (EDRDG)", approx_mb=22),
        Source("kanjidic2", f"{EDRDG}/kanjidic/kanjidic2.xml.gz", "kanjidic2.xml.gz", "kanjidic2",
               "CC BY-SA 4.0 (EDRDG)", approx_mb=2),
        Source("cedict", "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.zip",
               "cedict_1_0_ts_utf-8_mdbg.zip", "cedict", "CC BY-SA 4.0 (MDBG)", approx_mb=4),
        Source("handedict", "https://github.com/gugray/HanDeDict/raw/master/handedict.u8",
               "handedict.u8", "handedict", "CC BY-SA 3.0 (HanDeDict)", approx_mb=62),
    ]  # fmt: skip
    for lang, path in _FREQ_FILE.items():
        out.append(Source(f"freq-{lang}", f"{FREQ}/{path}", f"freq_{lang}.txt", "freq",
                          "MIT code / CC BY-SA 4.0 data (hermitdave/OpenSubtitles 2018)",
                          lang=lang, approx_mb=1))  # fmt: skip
    out.append(Source("pitch-ja", KANJIUM_ACCENTS, "pitch_ja.txt", "pitch", "CC BY-SA 4.0 (Kanjium)",
                      lang="ja", approx_mb=3))
    return out


# Wiktionary editions that exist as full-language kaikki extracts: <ed>-extract.jsonl.gz
EDITION_MB = {"de": 310, "ru": 309, "zh": 234, "ja": 65, "ko": 27, "vi": 34}


def kaikki_sources(editions: list[str], targets: list[str]) -> list[Source]:
    out: list[Source] = []
    for ed in editions:
        if ed == "en":  # English edition is published per target language
            for t in targets:
                name = _EN_EDITION_NAME[t]
                out.append(Source(
                    f"kaikki-en-{t}",
                    f"{KAIKKI}/dictionary/{name}/kaikki.org-dictionary-{name}.jsonl.gz",
                    f"kaikki-en-{t}.jsonl.gz", "kaikki", "CC BY-SA 4.0 / GFDL (Wiktionary)",
                    lang="en", flavor="en-lang", approx_mb=0))  # fmt: skip
        elif ed in EDITION_MB:
            out.append(Source(
                f"kaikki-{ed}", f"{KAIKKI}/dictionary/downloads/{ed}/{ed}-extract.jsonl.gz",
                f"kaikki-{ed}.jsonl.gz", "kaikki", "CC BY-SA 4.0 / GFDL (Wiktionary)",
                lang=ed, flavor="edition", approx_mb=EDITION_MB[ed]))  # fmt: skip
    return out
