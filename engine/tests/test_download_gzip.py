"""Corrupt .gz downloads are detected instead of silently truncating a dictionary build."""

from __future__ import annotations

import gzip

from app.ai.downloader import gzip_ok


def test_gzip_ok(tmp_path):
    good = tmp_path / "a.jsonl.gz"
    good.write_bytes(gzip.compress(b'{"word": "Hund"}\n' * 5000))
    assert gzip_ok(good)
    data = bytearray(good.read_bytes())
    bad = tmp_path / "b.jsonl.gz"
    bad.write_bytes(bytes(data[: len(data) // 2]) + b"\xff" * 64 + bytes(data[len(data) // 2 :]))
    assert not gzip_ok(bad)
    cut = tmp_path / "c.jsonl.gz"
    cut.write_bytes(bytes(data[: len(data) // 2]))
    assert not gzip_ok(cut)
