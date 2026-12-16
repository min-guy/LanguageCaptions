"""AI layer wiring (Phase 4): LLM result cache on the engine DB; stop model processes on shutdown."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.contracts.generated.HardwareProfile import Benchmark


def setup(ctx: Any) -> None:
    from app.ai import llm_tasks, runtime

    llm_tasks.bind_cache(ctx.db)
    from app.ai.hardware import set_benchmark_hook

    set_benchmark_hook(_benchmark)
    ctx.hub.on_session_closed.append(_release_session)
    from app.subtitles.autosync import register_whisper_aligner

    register_whisper_aligner(_WhisperAligner())
    ctx.extras.setdefault("on_stop", []).append(runtime.shutdown)
    if not ctx.config.worker_mode:  # 8B: the paired worker computer, if any
        from app.ai import remote

        remote.load(ctx)
        from app.ai import share

        ctx.extras.setdefault("on_start", []).append(lambda: share.load(ctx))  # "Let other computers use this one"
        ctx.extras.setdefault("on_stop", []).append(share.stop)


class _WhisperAligner:
    """Auto-sync method "whisper": speech regions come from Whisper segments instead of energy VAD
    (more robust with music/effects). Returns None when no ASR model is installed."""

    def align(self, cues: Any, pcm: Any, sample_rate: int) -> Any:
        import tempfile
        from pathlib import Path

        import numpy as np

        from app.ai import runtime
        from app.media.audio import write_wav16
        from app.subtitles.autosync import (
            DEFAULT_MAX_OFFSET_MS,
            FRAME_MS,
            cue_signal,
            estimate_offset,
        )

        x = np.asarray(pcm, dtype=np.float32).reshape(-1)
        if np.issubdtype(np.asarray(pcm).dtype, np.integer):
            x = x / 32768.0
        if sample_rate != 16000 and len(x):
            n = int(len(x) * 16000 / sample_rate)
            x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
        with tempfile.TemporaryDirectory() as d:
            wav = Path(d) / "sync.wav"
            write_wav16(wav, (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
            try:
                segs = runtime.transcribe(str(wav), None, word_timestamps=False, timeout=900)["segments"]
            except runtime.ModelUnavailable:
                return None
        if not segs or not cues:
            return None
        horizon = max(len(x) * 1000 // 16000 // FRAME_MS + 1, max(c.endMs for c in cues) // FRAME_MS + 1)
        speech = np.zeros(horizon, dtype=np.float32)
        for sg in segs:
            speech[int(sg["start"] * 1000) // FRAME_MS:int(sg["end"] * 1000) // FRAME_MS + 1] = 1.0
        return estimate_offset(speech, cue_signal(cues, horizon), FRAME_MS, DEFAULT_MAX_OFFSET_MS)


def _release_session(session: Any) -> None:
    """Free per-session audio/ASR/OCR state when the hub closes a session (idle or explicit close)."""
    from app.ai import live_asr
    from app.hub import audio_in
    from app.subtitles import ocr_track

    live_asr.stop(session.id)
    ocr_track.stop(session.id)
    audio_in.drop(session.id)


def _benchmark() -> Benchmark:
    """First-run benchmark (A4.1): Whisper on a 10 s clip, LLM tokens/s; each part only if its model is installed."""
    import tempfile
    import time
    from pathlib import Path

    import numpy as np

    from app.ai import runtime
    from app.contracts.generated.HardwareProfile import Benchmark
    from app.media.audio import write_wav16

    out: dict[str, float] = {}
    try:
        with tempfile.TemporaryDirectory() as d:
            wav = Path(d) / "bench.wav"
            t = np.arange(16000 * 10) / 16000
            pcm = (0.2 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2")
            write_wav16(wav, pcm.tobytes())
            start = time.monotonic()
            runtime.transcribe(str(wav), "en", word_timestamps=False, timeout=300)
            out["whisperSmallSec"] = round(time.monotonic() - start, 2)
    except runtime.ModelUnavailable:
        pass
    try:
        start = time.monotonic()
        text = runtime.chat([{"role": "user", "content": "Count from one to thirty in words."}], max_tokens=128)
        out["llmTokensPerSec"] = round(max(1, len(text) / 4) / (time.monotonic() - start), 1)
    except runtime.ModelUnavailable:
        pass
    return Benchmark(**out)
