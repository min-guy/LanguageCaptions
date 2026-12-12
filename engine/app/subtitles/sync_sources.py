"""6E: auto-sync sources (local file audio, Whisper segments, captured tab audio) + the hub handler.
with cue activity and returns the display offset (ms, positive = show subtitles later)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

FRAME_MS = 50
MAX_SHIFT_MS = 120_000


def activity_from_pcm(pcm16: bytes | np.ndarray, rate: int = 16000, frame_ms: int = FRAME_MS) -> np.ndarray:
    """Speech activity per frame from 16-bit PCM."""
    x = np.frombuffer(pcm16, dtype=np.int16) if isinstance(pcm16, bytes) else pcm16
    hop = rate * frame_ms // 1000
    n = len(x) // hop
    if n == 0:
        return np.zeros(0, dtype=bool)
    frames = x[: n * hop].astype(np.float32).reshape(n, hop) / 32768.0
    db = 10 * np.log10(np.mean(frames * frames, axis=1) + 1e-10)
    floor = np.percentile(db, 20)
    act = db > max(floor + 10.0, -50.0)
    # close tiny gaps / drop clicks (≈ speech-shaped activity)
    k = max(1, 200 // frame_ms)
    smooth = np.convolve(act.astype(np.float32), np.ones(k) / k, mode="same")
    return smooth > 0.5


def activity_from_spans(spans: list[tuple[float, float]], n: int, start_ms: float = 0,
                        frame_ms: int = FRAME_MS) -> np.ndarray:
    """Activity array from (start, end) spans in ms."""
    a = np.zeros(n, dtype=bool)
    for s, e in spans:
        i, j = int((s - start_ms) // frame_ms), int((e - start_ms) // frame_ms)
        if j > 0 and i < n:
            a[max(0, i):min(n, j)] = True
    return a


def best_offset(speech: np.ndarray, subs: np.ndarray, frame_ms: int = FRAME_MS,
                max_shift_ms: int = MAX_SHIFT_MS) -> tuple[int, float]:
    """Shift (ms) to add to cue times so they line up with speech; confidence in [0, 1]."""
    n = max(len(speech), len(subs))
    if n == 0 or not speech.any() or not subs.any():
        return 0, 0.0
    a = np.where(np.pad(speech, (0, n - len(speech))), 1.0, -0.25)
    b = np.where(np.pad(subs, (0, n - len(subs))), 1.0, -0.25)
    size = 1 << int(np.ceil(np.log2(2 * n)))
    corr = np.fft.irfft(np.fft.rfft(a, size) * np.conj(np.fft.rfft(b, size)), size)
    max_lag = min(n - 1, max_shift_ms // frame_ms)
    lags = np.concatenate([np.arange(0, max_lag + 1), np.arange(-max_lag, 0)])
    vals = np.concatenate([corr[: max_lag + 1], corr[size - max_lag:]])
    k = int(np.argmax(vals))
    best = float(vals[k])
    lag = int(lags[k])
    away = np.abs(lags - lag) > max(1, 1000 // frame_ms)
    second = float(vals[away].max()) if away.any() else 0.0
    conf = 0.0 if best <= 0 else float(max(0.0, min(1.0, (best - max(second, 0.0)) / best * 3)))
    # refine to sub-frame precision with a parabola through the peak
    if 0 < k < len(vals) - 1 and lags[k - 1] == lag - 1 and lags[k + 1] == lag + 1:
        y0, y1, y2 = vals[k - 1], vals[k], vals[k + 1]
        den = y0 - 2 * y1 + y2
        frac = 0.5 * (y0 - y2) / den if den else 0.0
        return round((lag + frac) * frame_ms), conf
    return lag * frame_ms, conf


def _cue_spans(track: dict[str, Any]) -> list[tuple[float, float]]:
    return [(float(c["startMs"]), float(c["endMs"])) for c in track.get("cues") or []]


def sync_local(engine: Any, media_id: str, track: dict[str, Any], method: str) -> tuple[int, float]:
    """Auto-sync a track against the local file's audio; returns (offset ms, confidence)."""
    from app.media.audio import extract_wav
    from app.media.library import media_dirs, playable_path

    path = playable_path(engine, media_id)
    if path is None:
        raise ValueError("no local file for this media")
    _, cache = media_dirs(engine)
    wav = extract_wav(Path(path), cache / f"{media_id}.16k.wav")
    if method == "whisper":
        from app.ai import runtime

        segs = runtime.transcribe(str(wav), str(track.get("lang") or "") or None)["segments"]
        spans = [(s["start"] * 1000, s["end"] * 1000) for s in segs]
        n = int(max(e for _, e in spans) // FRAME_MS) + 1 if spans else 0
        speech = activity_from_spans(spans, n)
    else:
        import wave

        with wave.open(str(wav), "rb") as w:
            speech = activity_from_pcm(w.readframes(w.getnframes()))
    subs = activity_from_spans(_cue_spans(track), len(speech))
    return best_offset(speech, subs)


def sync_captured(session_id: str, track: dict[str, Any]) -> tuple[int, float]:
    """Tab audio (`audio_in`) mapped to media time through the session's playback log."""
    from app.hub import audio_in

    s = audio_in.stream(session_id)
    if not s.chunks:
        raise ValueError("no captured audio yet: activate the tab and play for a minute")
    marks: list[tuple[float, bool]] = []
    for c in list(s.chunks):
        act = activity_from_pcm(c.pcm)
        for i, on in enumerate(act):
            m = s.media_at(c.start_wall_ms + i * FRAME_MS)
            if m is not None:
                marks.append((m, bool(on)))
    if not marks:
        raise ValueError("no playback reports for the captured audio")
    lo = min(m for m, _ in marks)
    hi = max(m for m, _ in marks)
    n = int((hi - lo) // FRAME_MS) + 1
    speech = np.zeros(n, dtype=bool)
    for m, on in marks:
        if on:
            speech[int((m - lo) // FRAME_MS)] = True
    subs = activity_from_spans(_cue_spans(track), n, start_ms=lo)
    return best_offset(speech, subs, max_shift_ms=min(MAX_SHIFT_MS, int(hi - lo) // 2))


def handle(engine: Any, session: Any, req: Any) -> Any:
    """Autosync request handler: local file or captured tab audio."""
    from app.contracts import AutosyncResponse

    track = next((t for t in session.tracks if t.get("id") == req.trackId), None)
    if track is None:
        raise ValueError("unknown track")
    media_id = session.media.mediaId
    from app.media.library import playable_path

    if playable_path(engine, media_id) is not None:
        offset, conf = sync_local(engine, media_id, track, req.method)
    else:
        offset, conf = sync_captured(session.id, track)
    if conf >= 0.2:
        engine.db.execute("UPDATE media SET sub_offset_ms=? WHERE id=?", (offset, media_id))
    return AutosyncResponse(trackId=req.trackId, offsetMs=offset, confidence=round(conf, 3))
