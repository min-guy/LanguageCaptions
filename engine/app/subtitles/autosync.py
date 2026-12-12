"""Auto-sync (ffsubsync-like): speech-activity VAD vs cue on/off signal, FFT cross-correlation.

PCM input is mono, int16 or float. A Whisper-based aligner can be plugged in later through
``register_whisper_aligner`` (see ``WhisperAligner``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from app.contracts import AutosyncResponse, Cue

FRAME_MS = 10
DEFAULT_MAX_OFFSET_MS = 60_000


@dataclass
class SyncResult:
    """Best subtitle offset and how confident the match is."""
    offset_ms: int  # add this to cue times to line them up with the speech
    confidence: float  # 0..1


class WhisperAligner(Protocol):
    """Hook for Whisper-based alignment (4A/5E); returns None when it cannot decide."""

    def align(self, cues: list[Cue], pcm: NDArray[np.generic], sample_rate: int) -> SyncResult | None:
        ...


_whisper_aligner: WhisperAligner | None = None


def register_whisper_aligner(aligner: WhisperAligner | None) -> None:
    """Install the aligner used by method "whisper"."""
    global _whisper_aligner
    _whisper_aligner = aligner


def _to_float(pcm: NDArray[np.generic]) -> NDArray[np.float32]:
    a = np.asarray(pcm)
    if a.ndim > 1:
        a = a.mean(axis=1)
    if np.issubdtype(a.dtype, np.integer):
        return (a.astype(np.float32) / float(np.iinfo(a.dtype).max)).astype(np.float32)
    return a.astype(np.float32)


def _dilate(x: NDArray[np.float32], k: int) -> NDArray[np.float32]:
    return (np.convolve(x, np.ones(k, dtype=np.float32), mode="same") > 0.5).astype(np.float32)


def _erode(x: NDArray[np.float32], k: int) -> NDArray[np.float32]:
    return (np.convolve(x, np.ones(k, dtype=np.float32), mode="same") >= k - 0.5).astype(
        np.float32
    )


def energy_vad(
    pcm: NDArray[np.generic], sample_rate: int, frame_ms: int = FRAME_MS
) -> NDArray[np.float32]:
    """Energy VAD -> per-frame 0/1 speech signal (adaptive threshold, short-gap smoothing)."""
    x = _to_float(pcm)
    hop = max(1, sample_rate * frame_ms // 1000)
    n = len(x) // hop
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    frames = x[: n * hop].reshape(n, hop)
    rms = np.sqrt((frames**2).mean(axis=1))
    floor, peak = np.percentile(rms, 10), np.percentile(rms, 95)
    if peak <= 1e-6 or peak < floor * 1.5:
        return np.zeros(n, dtype=np.float32)
    thresh = floor + 0.2 * (peak - floor)
    speech = (rms > thresh).astype(np.float32)
    # smoothing: close gaps < 150 ms (dilate+erode), drop blips < 50 ms (erode+dilate)
    closed = _erode(_dilate(speech, max(1, 150 // frame_ms)), max(1, 150 // frame_ms))
    return _dilate(_erode(closed, 5), 5)


def cue_signal(cues: list[Cue], n_frames: int, frame_ms: int = FRAME_MS) -> NDArray[np.float32]:
    """1/0 per frame: where the cues say someone speaks."""
    sig = np.zeros(n_frames, dtype=np.float32)
    for c in cues:
        a, b = c.startMs // frame_ms, -(-c.endMs // frame_ms)
        if a < n_frames and b > a:
            sig[a : min(b, n_frames)] = 1.0
    return sig


def estimate_offset(
    speech: NDArray[np.float32],
    cues_sig: NDArray[np.float32],
    frame_ms: int = FRAME_MS,
    max_offset_ms: int = DEFAULT_MAX_OFFSET_MS,
) -> SyncResult:
    """Cross-correlate (zero-mean) and return the cue shift that best matches the speech."""
    n = min(len(speech), len(cues_sig))
    if n < 10 or not speech[:n].any() or not cues_sig[:n].any():
        return SyncResult(0, 0.0)
    s = speech[:n] - speech[:n].mean()
    c = cues_sig[:n] - cues_sig[:n].mean()
    size = 1 << (2 * n - 1).bit_length()
    fs, fc = np.fft.rfft(s, size), np.fft.rfft(c, size)
    corr = np.fft.irfft(fs * np.conj(fc), size)  # corr[d] = sum_t s[t+d] * c[t]
    max_lag = min(max_offset_ms // frame_ms, n - 1)
    lags = np.arange(-max_lag, max_lag + 1)
    vals = corr[lags % size]
    norm = float(np.sqrt((s**2).sum() * (c**2).sum())) or 1.0
    best = int(np.argmax(vals))
    peak = float(vals[best]) / norm
    # confidence: peak height blended with distinctness from the best peak >= 1 s away
    far = np.abs(lags - lags[best]) * frame_ms >= 1000
    second = float(vals[far].max()) / norm if far.any() else 0.0
    distinct = 1.0 if peak <= 0 else max(0.0, (peak - max(second, 0.0)) / peak)
    conf = float(np.clip(peak, 0, 1) * (0.5 + 0.5 * distinct))
    return SyncResult(int(lags[best]) * frame_ms, conf)


def autosync_from_pcm(
    cues: list[Cue],
    pcm: NDArray[np.generic],
    sample_rate: int,
    max_offset_ms: int = DEFAULT_MAX_OFFSET_MS,
) -> SyncResult:
    """Offset from raw audio: energy VAD vs cue timing."""
    speech = energy_vad(pcm, sample_rate)
    if not len(speech) or not cues:
        return SyncResult(0, 0.0)
    horizon = max(len(speech), max(c.endMs for c in cues) // FRAME_MS + 1)
    sig = cue_signal(cues, horizon)
    sp = np.zeros(horizon, dtype=np.float32)
    sp[: len(speech)] = speech
    return estimate_offset(sp, sig, FRAME_MS, max_offset_ms)


def autosync(
    track_id: str,
    cues: list[Cue],
    pcm: NDArray[np.generic],
    sample_rate: int,
    method: str = "captured_audio",
) -> AutosyncResponse:
    """Auto-sync a track against audio with the chosen method."""
    if method == "whisper":
        if _whisper_aligner is None:
            raise ValueError("Whisper alignment needs the AI plugin")
        res = _whisper_aligner.align(cues, pcm, sample_rate)
        if res is None:
            return AutosyncResponse(trackId=track_id, offsetMs=None, confidence=0.0)
    else:
        res = autosync_from_pcm(cues, pcm, sample_rate)
    return AutosyncResponse(trackId=track_id, offsetMs=res.offset_ms, confidence=res.confidence)
