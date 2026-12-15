"""Cut audio clips and extract frames with ffmpeg (PRODUCTION_PLAN §A8, risk D2).

ffmpeg runs as a subprocess with a timeout, `prlimit` CPU/memory limits and no network
(`-protocol_whitelist file,crypto`), because media files may be malicious.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path

DEFAULT_PAD_MS = 150
TIMEOUT_S = 30
_CPU_LIMIT_S = 60
_MEM_LIMIT = 4 * 1024**3


class ClipError(RuntimeError):
    """ffmpeg missing, failed or timed out."""


def ffmpeg_path() -> str:
    """ffmpeg binary path."""
    path = shutil.which("ffmpeg")
    if not path:
        raise ClipError("ffmpeg not found on PATH")
    return path


def _run(args: list[str]) -> None:
    cmd = [ffmpeg_path(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args]
    prlimit = shutil.which("prlimit")
    if prlimit:
        cmd = [prlimit, f"--cpu={_CPU_LIMIT_S}", f"--as={_MEM_LIMIT}", *cmd]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired as e:
        raise ClipError("ffmpeg timed out") from e
    if proc.returncode != 0:
        raise ClipError(proc.stderr.decode(errors="replace").strip()[-400:] or "ffmpeg failed")


def _secs(ms: int) -> str:
    return f"{max(ms, 0) / 1000:.3f}"


def _src(path: Path) -> list[str]:
    return ["-protocol_whitelist", "file,crypto", "-i", str(path)]


def cut_audio(
    src: Path, start_ms: int, end_ms: int, out: Path, pad_ms: int = DEFAULT_PAD_MS
) -> Path:
    """Cut [start-pad, end+pad] of the first audio stream to mono Opus."""
    start = max(start_ms - pad_ms, 0)
    dur = max(end_ms + pad_ms - start, 200)
    out.parent.mkdir(parents=True, exist_ok=True)
    _run(
        ["-ss", _secs(start), *_src(src), "-t", _secs(dur), "-vn", "-sn", "-map", "0:a:0",
         "-ac", "1", "-c:a", "libopus", "-b:a", "48k", "-application", "voip", str(out)]
    )
    return out


def extract_frame(src: Path, at_ms: int, out: Path, max_width: int = 640) -> Path:
    """Extract one video frame at `at_ms` as WebP (downscaled to `max_width`). Written to a temporary file and moved
    into place, so `out` is never a half-written or empty file; a seek past the end (no frame) raises ClipError."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.stem}.{os.getpid()}.{threading.get_ident()}.tmp{out.suffix}")
    try:
        _run(
            ["-ss", _secs(at_ms), *_src(src), "-frames:v", "1", "-an", "-sn",
             "-vf", f"scale='min({max_width},iw)':-2", "-c:v", "libwebp", "-quality", "75", str(tmp)]
        )
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise ClipError(f"no video frame at {at_ms} ms")
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out
