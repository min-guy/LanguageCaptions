"""Build a tiny dict.db from data-pipeline/tests/fixtures (no network). Used by pipeline + engine tests."""

from __future__ import annotations

from pathlib import Path

from .build import build
from .sources import Source

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"


def build_fixture_db(out: Path, fixtures: Path = FIXTURES) -> Path:
    L = "fixture"
    srcs = [
        Source("jmdict", L, "jmdict_sample.xml", "jmdict", L),
        Source("kanjidic2", L, "kanjidic2_sample.xml", "kanjidic2", L),
        Source("cedict", L, "cedict_sample.u8", "cedict", L),
        Source("handedict", L, "handedict_sample.u8", "handedict", L),
        Source("freq-ja", L, "freq_ja.txt", "freq", L, lang="ja"),
        Source("freq-zh", L, "freq_zh.txt", "freq", L, lang="zh"),
        Source("pitch-ja", L, "pitch_ja.txt", "pitch", L, lang="ja"),
        Source("kaikki-de", L, "kaikki-de-sample.jsonl.gz", "kaikki", L, lang="de", flavor="edition"),
        Source("kaikki-en-ko", L, "kaikki-en-ko-sample.jsonl", "kaikki", L, lang="en",
               flavor="en-lang"),
    ]  # fmt: skip
    paths = {s.id: fixtures / s.filename for s in srcs}
    return build(out, paths, sources=srcs, targets=["ja", "ko", "zh", "vi", "de", "ru", "en"],
                 log=lambda *_: None)
