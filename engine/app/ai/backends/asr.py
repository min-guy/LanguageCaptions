"""faster-whisper ASR backend (4A), hosted in the AI worker process.

Job: ``{"audio": path, "lang": "ja"|None, "word_timestamps": bool}``
Result: ``{"language", "duration", "segments": [{start, end, text, avg_logprob, no_speech_prob,
compression_ratio, words: [{start, end, word, probability}]}]}`` (seconds), already filtered for
hallucinations (§A12.4 M3).
"""

from __future__ import annotations

import re
from typing import Any

from app.ai.availability import base_availability
from app.ai.backend import BaseModelBackend, Placement
from app.contracts import HardwareProfile, ModelAvailability, ModelRegistryEntry

BACKEND_NAME = "faster_whisper"

# Phrases Whisper is known to invent on silence/music (per language, lowercase substrings).
HALLUCINATIONS = (
    "thanks for watching", "thank you for watching", "subscribe", "subtitles by", "amara.org",
    "ご視聴ありがとうございました", "チャンネル登録", "시청해 주셔서 감사합니다", "구독", "请不吝点赞",
    "字幕由", "感谢观看", "untertitel im auftrag", "untertitel von", "продолжение следует",
    "редактор субтитров", "hãy subscribe", "cảm ơn các bạn đã theo dõi",
)


def filter_segments(segs: list[dict[str, Any]], *, min_logprob: float = -1.0,
                    max_no_speech: float = 0.6, max_repeats: int = 2) -> list[dict[str, Any]]:
    """Drop hallucinated / low-confidence / repeated segments (§A12.4 M3)."""
    out: list[dict[str, Any]] = []
    run_text, run = "", 0
    for s in segs:
        text = str(s.get("text", "")).strip()
        norm = re.sub(r"\W+", "", text.lower())
        if not norm:
            continue
        if any(h in text.lower() for h in HALLUCINATIONS):
            continue
        if s.get("avg_logprob", 0.0) < min_logprob and s.get("no_speech_prob", 0.0) > max_no_speech:
            continue
        if s.get("compression_ratio", 1.0) > 2.6:
            continue
        if norm == run_text:
            run += 1
            if run >= max_repeats:
                continue
        else:
            run_text, run = norm, 0
        out.append({**s, "text": text})
    return out


def load_audio(path: str) -> Any:
    """16 kHz mono PCM WAV (from `app.media.audio.extract_wav`) → float32 array (avoids PyAV)."""
    import wave

    import numpy as np

    with wave.open(path, "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            return path  # let faster-whisper decode other formats itself
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


class FasterWhisperBackend(BaseModelBackend):
    """Batch ASR with faster-whisper (CTranslate2); word timestamps + hallucination filter."""
    def __init__(self) -> None:
        super().__init__()
        self._model: Any = None

    def _load(self, spec: ModelRegistryEntry, placement: Placement) -> None:
        from app.ai.cuda_libs import preload

        preload()
        from faster_whisper import WhisperModel

        from app.ai.registry import get_item

        item = get_item(spec.id)
        if item is None:
            raise RuntimeError(f"unknown model {spec.id}")
        opts = item.options
        gpu = placement == Placement.GPU
        compute = str(opts.get("compute_type", "int8"))
        if not gpu and compute == "float16":
            compute = "int8"
        self._model = WhisperModel(
            str(item.local_dir()), device="cuda" if gpu else "cpu",
            compute_type=compute if gpu else ("int8" if compute.startswith("int8") else compute),
            cpu_threads=0, num_workers=1, local_files_only=True,
        )

    def _unload(self) -> None:
        self._model = None
        import gc

        gc.collect()

    def _run(self, job: Any) -> Any:
        segments, info = self._model.transcribe(
            load_audio(job["audio"]),
            language=job.get("lang"),  # forced per media (no per-chunk auto-detect, M3)
            task="transcribe",
            beam_size=5,
            vad_filter=True,
            # lenient VAD: dialogue over music/background noise was being cut as non-speech
            vad_parameters={"threshold": 0.3, "min_silence_duration_ms": 1000, "speech_pad_ms": 400},
            condition_on_previous_text=False,
            no_speech_threshold=0.6,
            compression_ratio_threshold=2.4,
            log_prob_threshold=-1.0,
            word_timestamps=bool(job.get("word_timestamps", True)),
        )
        segs: list[dict[str, Any]] = []
        for s in segments:
            segs.append({
                "start": s.start, "end": s.end, "text": s.text, "avg_logprob": s.avg_logprob,
                "no_speech_prob": s.no_speech_prob, "compression_ratio": s.compression_ratio,
                "words": [{"start": w.start, "end": w.end, "word": w.word, "probability": w.probability}
                          for w in (s.words or [])],
            })
        return {"language": info.language, "duration": info.duration, "segments": filter_segments(segs)}

    def estimate(self, spec: ModelRegistryEntry, hw: HardwareProfile) -> ModelAvailability:
        return base_availability(spec, hw, installed=True)


def create() -> FasterWhisperBackend:
    return FasterWhisperBackend()


def segments_to_json3(segs: list[dict[str, Any]]) -> dict[str, Any]:
    """Whisper segments → YouTube json3 (keeps word timings; parsed by the subtitle pipeline)."""
    events: list[dict[str, Any]] = []
    for s in segs:
        start = round(s["start"] * 1000)
        end = max(start + 1, round(s["end"] * 1000))
        words = s.get("words") or []
        if words:
            seg_list = [{"utf8": w["word"], "tOffsetMs": max(0, round(w["start"] * 1000) - start)}
                        for w in words]
        else:
            seg_list = [{"utf8": s["text"]}]
        events.append({"tStartMs": start, "dDurationMs": end - start, "segs": seg_list})
    return {"events": events}
