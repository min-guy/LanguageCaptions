"""A corrupt kaikki download must fail the build, not silently drop the rest of the file."""

from __future__ import annotations

import gzip
import random

import pytest

from dictpipe.download import gzip_ok
from dictpipe.parsers import iter_jsonl


def _payload() -> bytes:
    rnd = random.Random(1)  # incompressible-ish text so the stream has many deflate blocks
    return b"".join(b'{"word": "w%d", "x": "%s"}\n' % (i, b"%x" % rnd.getrandbits(256)) for i in range(20000))


def test_corrupt_gzip_raises(tmp_path):
    raw = gzip.compress(_payload())
    p = tmp_path / "kaikki-x.jsonl.gz"
    p.write_bytes(raw[: len(raw) // 2] + b"\x00" * 4096 + raw[len(raw) // 2 + 4096 :])
    assert not gzip_ok(p)
    with pytest.raises(ValueError, match="corrupt"):
        list(iter_jsonl(p))


def test_truncated_prefix_still_reads(tmp_path):
    raw = gzip.compress(_payload())
    p = tmp_path / "kaikki-x.jsonl.gz.prefix1mb"
    p.write_bytes(raw[: len(raw) // 3])
    assert 0 < len(list(iter_jsonl(p))) < 20000
    full = tmp_path / "kaikki-y.jsonl.gz"
    full.write_bytes(raw)
    assert gzip_ok(full) and len(list(iter_jsonl(full))) == 20000
