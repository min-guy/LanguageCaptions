"""yt-dlp is upgraded in place (jobs/kinds/ytdlp_update.py) while the engine runs; a download that imports one of
its extractors during the swap fails with "No module named 'yt_dlp.extractor.generic'" (seen). Downloads hold the
lock shared, the upgrade exclusively: it waits for running downloads, and new ones wait for it."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

_cond = threading.Condition()
_users = 0
_updating = False


@contextmanager
def using() -> Iterator[None]:
    """Held while yt-dlp runs (many at once)."""
    global _users
    with _cond:
        _cond.wait_for(lambda: not _updating)
        _users += 1
    try:
        yield
    finally:
        with _cond:
            _users -= 1
            _cond.notify_all()


@contextmanager
def updating() -> Iterator[None]:
    """Held while yt-dlp's files are replaced (alone)."""
    global _updating
    with _cond:
        _cond.wait_for(lambda: not _updating)
        _updating = True  # set first: new downloads wait from now on
        _cond.wait_for(lambda: _users == 0)
    try:
        yield
    finally:
        with _cond:
            _updating = False
            _cond.notify_all()
