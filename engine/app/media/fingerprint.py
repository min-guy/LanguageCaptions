"""6D: confirm (or undo) a title-based mirror link by listening.

Two pages whose titles give the same series and episode are linked (`subtitles.identity.auto_link`). While tab
audio reaches the engine (live subtitles, auto-sync, OCR all stream it), 30 s of it at a known playback time are
fingerprinted with Chromaprint (`fpcalc -raw`) and compared with the other copy: its video file (downloaded or
local) around the same time, else a snippet kept from an earlier session of it. The comparison slides one
fingerprint over the other (mirrors add or cut intros and ads). Clearly the same audio → the link is marked
confirmed; clearly different → the items are unlinked and not linked again by title.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

from app.hub import audio_in

log = logging.getLogger(__name__)

ITEM_MS = 4096 / 3 / 11025 * 1000  # one Chromaprint item (≈124 ms)
SNIPPET_MS = 30_000
# share of equal fingerprint bits at the best shift, and how far that stands above the typical shift (a real
# match is one sharp peak; similar-sounding but different audio scores high everywhere or nowhere)
SAME = (0.85, 0.15)
DIFFERENT = (0.75, 0.08)  # below either: different audio
MAX_SHIFT_MS = 120_000  # intros/ads added or cut by a mirror
REF_SPAN_MS = (90_000, 120_000)  # reference audio read before / after the snippet's time
KEEP_SNIPPETS = 4


def available() -> bool:
    return shutil.which("fpcalc") is not None


def _fpcalc(path: Path) -> np.ndarray:
    exe = shutil.which("fpcalc")
    if exe is None:
        raise RuntimeError("fpcalc (Chromaprint) is not installed")
    out = subprocess.run([exe, "-raw", "-plain", "-length", "600", str(path)], capture_output=True, text=True,
                         timeout=60, check=False)
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(f"fpcalc failed: {out.stderr.strip()[:200]}")
    return np.array([int(x) for x in out.stdout.strip().split(",") if x], dtype=np.uint32)


def from_pcm(pcm: bytes, rate: int = audio_in.SAMPLE_RATE) -> np.ndarray:
    """Fingerprint of 16-bit mono PCM."""
    with tempfile.TemporaryDirectory() as d:
        wav = Path(d) / "a.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        return _fpcalc(wav)


def from_file(src: Path, start_ms: int, dur_ms: int) -> tuple[np.ndarray, int]:
    """Fingerprint of a video file's audio from `start_ms` (clamped to 0) for `dur_ms`; returns it and the start."""
    from app.media.clips import _run, _secs, _src

    start_ms = max(0, start_ms)
    with tempfile.TemporaryDirectory() as d:
        wav = Path(d) / "a.wav"
        _run(["-ss", _secs(start_ms), *_src(src), "-t", _secs(dur_ms), "-vn", "-ac", "1", "-ar", "16000", str(wav)])
        return _fpcalc(wav), start_ms


def similarity(a: np.ndarray, b: np.ndarray, max_shift: int) -> tuple[float, float]:
    """Best share of equal bits of `a` laid over `b` at a shift (in items) within ±max_shift, and how far it is
    above the median shift."""
    if len(a) < 40 or len(b) < 40:
        return 0.0, 0.0
    need = max(40, len(a) * 2 // 3)
    scores: list[float] = []
    for shift in range(-max_shift, max_shift + 1):
        lo_a, lo_b = max(0, -shift), max(0, shift)
        n = min(len(a) - lo_a, len(b) - lo_b)
        if n < need:
            continue
        diff = np.bitwise_xor(a[lo_a:lo_a + n], b[lo_b:lo_b + n])
        scores.append(1.0 - float(np.bitwise_count(diff).sum()) / (32 * n))
    if not scores:
        return 0.0, 0.0
    best = max(scores)
    return best, best - float(np.median(scores))


def compare_with(engine: Any, other_id: str, fp: np.ndarray, media_ms: float) -> tuple[float, float] | None:
    """How alike this snippet (playing at `media_ms`) is to `other_id`'s audio, or None with nothing to compare."""
    from app.media import identity, library

    src = library.playable_path(engine, other_id) or identity.local_file(engine, other_id)
    if src is not None:
        ref, _ = from_file(src, int(media_ms) - REF_SPAN_MS[0], sum(REF_SPAN_MS) + SNIPPET_MS)
        return similarity(fp, ref, len(ref))
    best: tuple[float, float] | None = None
    for snip in engine.prefs.get(f"fp:{other_id}") or []:
        ref = np.array(snip["fp"], dtype=np.uint32)
        if abs(float(snip["startMs"]) - media_ms) > MAX_SHIFT_MS + SNIPPET_MS:
            continue
        score = similarity(fp, ref, len(fp) + len(ref))
        best = score if best is None else max(best, score)
    return best


def _remember(engine: Any, media_id: str, fp: np.ndarray, media_ms: float) -> None:
    snips = list(engine.prefs.get(f"fp:{media_id}") or [])
    snips.append({"startMs": round(media_ms), "fp": [int(x) for x in fp]})
    engine.prefs.set(f"fp:{media_id}", snips[-KEEP_SNIPPETS:])


def snippet(session_id: str, now_wall_ms: float | None = None) -> tuple[bytes, float] | None:
    """The last ~30 s of tab audio if it played straight through at 1× (no seek or pause); with its media time."""
    s = audio_in.stream(session_id)
    if not s.chunks:
        return None
    last = s.chunks[-1]
    end = min(now_wall_ms or float("inf"), last.start_wall_ms + last.duration_ms) - 1000
    start = end - SNIPPET_MS
    m0, m1 = s.media_at(start), s.media_at(end)
    if m0 is None or m1 is None or abs((m1 - m0) - SNIPPET_MS) > 1500:
        return None
    pcm = s.pcm_between(start, end)
    if len(pcm) < (SNIPPET_MS - 2000) * audio_in.SAMPLE_RATE * 2 // 1000:
        return None
    return pcm, m0


def check(engine: Any, session_id: str, media_id: str) -> str | None:
    """Fingerprint the session's recent audio; confirm or undo its title-based links. Returns "confirmed",
    "different" or None (not enough audio, nothing to compare, or undecided)."""
    from app.media import identity

    got = snippet(session_id)
    if got is None:
        return None
    pcm, media_ms = got
    fp = from_pcm(pcm)
    _remember(engine, media_id, fp, media_ms)
    others = [m for m in identity.group(engine, media_id) if m != media_id]
    scores = {o: s for o in others if (s := compare_with(engine, o, fp, media_ms)) is not None}
    if not scores:
        return None
    def same(s: tuple[float, float]) -> bool:
        return s[0] >= SAME[0] and s[1] >= SAME[1]

    if any(same(s) for s in scores.values()):
        for o, s in scores.items():
            if same(s):
                identity.mark(engine, media_id, o, "confirmed")
        log.info("media %s: same audio as its mirror %s", media_id, scores)
        return "confirmed"
    if all(s[0] < DIFFERENT[0] or s[1] < DIFFERENT[1] for s in scores.values()):
        for o in scores:
            identity.unlink(engine, media_id, o)
        log.info("media %s: different audio from the episode it was linked to by title %s: unlinked", media_id, scores)
        return "different"
    return None


# -- when to check: while tab audio streams, once 30 s have played, again later if undecided ---------------
_state: dict[str, tuple[int, float, bool]] = {}  # session → (tries, last try wall time, running)
_lock = threading.Lock()
TRIES = 3
RETRY_S = 60.0


def maybe_check(engine: Any, session: Any) -> None:
    """Called for every tab-audio chunk: start a background check when one is due (site/generic media only)."""
    media = session.media
    if media.source not in ("site", "generic") or not available():
        return
    from app.media import identity

    if identity.confirmed(engine, media.mediaId):
        return
    if audio_in.stream(session.id).seconds() < SNIPPET_MS / 1000 + 2:
        return
    now = time.time()
    with _lock:
        tries, last, running = _state.get(session.id, (0, 0.0, False))
        if running or tries >= TRIES or now - last < RETRY_S:
            return
        _state[session.id] = (tries + 1, now, True)

    def run() -> None:
        try:
            result = check(engine, session.id, media.mediaId)
        except Exception:
            log.info("fingerprint check failed", exc_info=True)
            result = None
        with _lock:
            t, last_try, _ = _state.get(session.id, (TRIES, now, False))
            _state[session.id] = (TRIES if result else t, last_try, False)

    threading.Thread(target=run, name="fingerprint", daemon=True).start()
