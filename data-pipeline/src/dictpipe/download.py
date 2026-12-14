"""Downloader with sha256 trust-on-first-use lock file, resume, and prefix (sample) mode."""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

from .sources import Source

UA = "Mozilla/5.0 (compatible; lla-dictpipe/0.1)"  # kaikki.org rejects the default urllib UA
LOCK_PATH = Path(__file__).resolve().parents[2] / "sources.lock.json"


class LockMismatch(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def load_lock(path: Path = LOCK_PATH) -> dict[str, dict[str, object]]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_lock(lock: dict[str, dict[str, object]], path: Path = LOCK_PATH) -> None:
    path.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def local_name(src: Source, prefix_mb: int | None) -> str:
    if prefix_mb and src.streamed:
        return f"{src.filename}.prefix{prefix_mb}mb"
    return src.filename


def _fetch(url: str, dest: Path, byte_limit: int | None, log) -> None:
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if byte_limit is not None and have >= byte_limit:
        part.replace(dest)
        return
    headers = {"User-Agent": UA}
    if have:
        headers["Range"] = f"bytes={have}-" + (str(byte_limit - 1) if byte_limit else "")
    elif byte_limit:
        headers["Range"] = f"bytes=0-{byte_limit - 1}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        resumed = have and r.status == 206
        mode = "ab" if resumed else "wb"
        total = int(r.headers.get("Content-Length", 0)) + (have if resumed else 0)
        done = have if resumed else 0
        with part.open(mode) as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
                done += len(chunk)
                if log and total:
                    log(f"\r  {dest.name}: {done >> 20}/{total >> 20} MB", end="")
        if byte_limit and done > byte_limit:  # server ignored Range
            with part.open("r+b") as f:
                f.truncate(byte_limit)
    if log:
        log("")
    if byte_limit is None and dest.name.endswith(".gz") and not gzip_ok(part):
        part.unlink()  # e.g. a resume stitched onto a part of an older upstream file
        raise RuntimeError(f"corrupt gzip from {url}; deleted, run again to re-download")
    part.replace(dest)


def gzip_ok(path: Path) -> bool:
    """Whether a .gz file decompresses to the end without error (streamed)."""
    import zlib

    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        with path.open("rb") as f:
            while chunk := f.read(1 << 20):
                dec.decompress(chunk)
    except zlib.error:
        return False
    return dec.eof


def ensure(src: Source, raw_dir: Path, *, prefix_mb: int | None = None, update_lock: bool = False,
           lock_path: Path = LOCK_PATH, log=print) -> Path:
    """Return the local path for `src`, downloading if needed; verify/record sha256."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    name = local_name(src, prefix_mb)
    dest = raw_dir / name
    lock = load_lock(lock_path)
    pinned = lock.get(name)
    if dest.exists():
        if pinned and sha256_file(dest) != pinned["sha256"] and not update_lock:
            raise LockMismatch(f"{name}: cached file does not match sources.lock.json "
                               "(delete it or pass --update-lock)")
    else:
        log(f"downloading {src.url}")
        _fetch(src.url, dest, prefix_mb * 1_000_000 if prefix_mb and src.streamed else None, log)
    digest = sha256_file(dest)
    if pinned is None or update_lock:
        lock[name] = {"url": src.url, "sha256": digest, "bytes": dest.stat().st_size}
        save_lock(lock, lock_path)
    elif pinned["sha256"] != digest:
        raise LockMismatch(f"{name}: sha256 {digest} != locked {pinned['sha256']}; upstream "
                           "changed. Re-run with --update-lock to accept the new file.")
    return dest


if __name__ == "__main__":  # pragma: no cover
    print("use `dictpipe download`", file=sys.stderr)
