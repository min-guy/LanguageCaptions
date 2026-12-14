"""Resumable downloader: HTTP Range + ``.part`` files + sha256 (A13.2).

* Requests go through the ``app.net`` gateway (guarded client; refuses while Offline mode is on).
* Files with a known sha256 are verified. Files without one are trust-on-first-use: the digest of
  the first completed download is recorded in ``<models>/.tofu.json`` and later downloads of the
  same URL must match it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path

import httpx

from app.net import NetworkUnavailable

from .paths import models_dir
from .registry import RegistryItem, extract_archive

log = logging.getLogger(__name__)

ProgressFn = Callable[[int, int | None], None]  # (bytes_done, bytes_total or None)
CHUNK = 1024 * 1024


class DownloadError(Exception):
    """A model/asset download failed (network, checksum, disk)."""


class OfflineError(DownloadError, NetworkUnavailable):
    """Network use refused because Offline mode is on."""


class Cancelled(DownloadError):
    """The download was cancelled by the user."""


_tofu_lock = threading.Lock()


def _tofu_path() -> Path:
    return models_dir() / ".tofu.json"


def _tofu_get(url: str) -> str | None:
    try:
        return json.loads(_tofu_path().read_text(encoding="utf-8")).get(url)
    except (OSError, ValueError):
        return None


def _tofu_put(url: str, digest: str) -> None:
    with _tofu_lock:
        try:
            data = json.loads(_tofu_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data[url] = digest
        _tofu_path().parent.mkdir(parents=True, exist_ok=True)
        _tofu_path().write_text(json.dumps(data, indent=2), encoding="utf-8")


def _check_allowed(url: str) -> None:
    """Raises ``app.net.OfflineError`` (a NetworkUnavailable: jobs wait instead of failing)."""
    from app.net import get_gateway

    get_gateway().guard(url)
    from .state import offline_mode

    if offline_mode():
        raise OfflineError("Offline mode is on; downloads are disabled")


def make_client() -> httpx.Client:
    """HTTP client for downloads (redirects, timeouts, routed through the net gateway)."""
    from app.net import get_gateway

    return get_gateway().client(follow_redirects=True, timeout=httpx.Timeout(30.0, read=60.0))


def file_sha256(path: Path) -> str:
    """SHA-256 hex digest of a file, read in chunks."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def download_file(
    url: str,
    dest: Path,
    *,
    sha256: str | None = None,
    progress: ProgressFn | None = None,
    client: httpx.Client | None = None,
    cancel: threading.Event | None = None,
    max_restarts: int = 1,
) -> Path:
    """Download ``url`` to ``dest`` (resuming ``dest.part``), verify, and atomically rename."""
    if dest.exists() and (sha256 is None or file_sha256(dest) == sha256):
        return dest
    _check_allowed(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    own = client is None
    http = client or make_client()
    try:
        for attempt in range(max_restarts + 1):
            offset = part.stat().st_size if part.exists() else 0
            # identity: Content-Length must describe the bytes we write (httpx decodes gzip, so a compressed
            # length would never match), and byte ranges only make sense on the uncompressed file.
            headers = {"Accept-Encoding": "identity", **({"Range": f"bytes={offset}-"} if offset else {})}
            with http.stream("GET", url, headers=headers) as r:
                if r.status_code == 416:  # nothing left to fetch, or stale part
                    if offset and _verify_ok(part, sha256, url):
                        break
                    part.unlink(missing_ok=True)
                    continue
                if r.status_code not in (200, 206):
                    raise DownloadError(f"HTTP {r.status_code} for {url}")
                if r.status_code == 200 and offset:  # server ignored Range: start over
                    offset = 0
                encoded = r.headers.get("content-encoding", "identity") != "identity"
                length = None if encoded else int(r.headers.get("content-length", 0)) or None
                total = (offset + length) if length else None
                done = offset
                with open(part, "ab" if offset else "wb") as f:
                    for chunk in r.iter_bytes(CHUNK):
                        if cancel is not None and cancel.is_set():
                            raise Cancelled(url)
                        f.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
                if total is not None and done != total:
                    raise DownloadError(f"incomplete download of {url}: {done}/{total} bytes")
            break
        else:
            raise DownloadError(f"could not complete download of {url}")
    finally:
        if own:
            http.close()

    if dest.name.endswith(".gz") and not gzip_ok(part):
        part.unlink(missing_ok=True)  # e.g. a resume stitched onto a part of an older upstream file
        raise DownloadError(f"corrupt gzip from {url}; deleted, retry to download it again")
    digest = file_sha256(part)
    if sha256 and digest != sha256.lower():
        part.unlink(missing_ok=True)
        raise DownloadError(f"sha256 mismatch for {url}: expected {sha256}, got {digest}")
    if not sha256:
        known = _tofu_get(url)
        if known and known != digest:
            part.unlink(missing_ok=True)
            raise DownloadError(f"{url} changed since first download (TOFU mismatch)")
        if not known:
            _tofu_put(url, digest)
    os.replace(part, dest)
    return dest


def gzip_ok(path: Path) -> bool:
    """Whether a .gz file decompresses to the end without error (streamed, constant memory)."""
    import zlib

    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        with open(path, "rb") as f:
            while chunk := f.read(CHUNK):
                dec.decompress(chunk)
    except zlib.error:
        return False
    return dec.eof


def _verify_ok(path: Path, sha256: str | None, url: str) -> bool:
    if sha256:
        return file_sha256(path) == sha256.lower()
    known = _tofu_get(url)
    return known is not None and file_sha256(path) == known


def download_item(
    item: RegistryItem,
    *,
    progress: ProgressFn | None = None,
    client: httpx.Client | None = None,
    cancel: threading.Event | None = None,
    base: Path | None = None,
) -> Path:
    """Download all files of a registry item; progress is aggregated over the whole item."""
    d = item.local_dir(base)
    sizes = [max(int(f.size_gb * 1024**3), 1) for f in item.files]
    grand = sum(sizes)
    finished = 0
    for f, sz in zip(item.files, sizes, strict=True):
        dest = d / f.name

        def cb(done: int, total: int | None, _base: int = finished) -> None:
            if progress:
                progress(_base + done, max(grand, _base + (total or done)))

        download_file(f.url, dest, sha256=f.sha256, progress=cb, client=client, cancel=cancel)
        finished += sz
        if progress:
            progress(finished, max(grand, finished))
        if item.extract:
            extract_archive(dest, d, item.extract)
    return d
