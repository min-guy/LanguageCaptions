"""6F: live transcription of tab audio (Tier 4).

VAD-segmented streaming: tab PCM (`app.hub.audio_in`) is cut into utterances at pauses (≥ 400 ms of
silence, or 6 s max), each utterance is transcribed by the ASR worker with the media's language forced, and
the resulting cue is mapped to media time through the session's playback log and pushed to panels with
`session.cueUpdate` (live). The cues accumulate into a stored `whisper` track so a rewatch is exact.
Typical delay: utterance length + ~0.5–1.5 s inference (§A12.4 M4).
"""

from __future__ import annotations

import logging
import queue
import tempfile
import threading
from pathlib import Path
from typing import Any

import numpy as np

from app.hub import audio_in

log = logging.getLogger(__name__)

FRAME_MS = 30
SILENCE_END_MS = 400
MAX_UTTERANCE_MS = 6000
MIN_UTTERANCE_MS = 300


class Segmenter:
    """Energy VAD with an adaptive noise floor; yields (start_wall_ms, pcm) utterances."""

    def __init__(self) -> None:
        self.floor_db = -60.0
        self.buf = bytearray()
        self.start_wall: float | None = None
        self.silence_ms = 0.0
        self.speech_ms = 0.0
        self._carry = b""
        self._carry_wall = 0.0

    def feed(self, chunk: audio_in.Chunk) -> list[tuple[float, bytes]]:
        out: list[tuple[float, bytes]] = []
        hop = 16 * FRAME_MS * 2
        data = self._carry + chunk.pcm
        wall0 = (self._carry_wall if self._carry else chunk.start_wall_ms)
        n = len(data) // hop
        for i in range(n):
            frame = data[i * hop:(i + 1) * hop]
            wall = wall0 + i * FRAME_MS
            x = np.frombuffer(frame, dtype=np.int16).astype(np.float32) / 32768.0
            db = float(10 * np.log10(np.mean(x * x) + 1e-10))
            speech = db > max(self.floor_db + 12.0, -48.0)
            if not speech:
                self.floor_db = 0.95 * self.floor_db + 0.05 * db
            if self.start_wall is None:
                if speech:
                    self.start_wall = wall
                    self.buf = bytearray(frame)
                    self.silence_ms = 0.0
                    self.speech_ms = FRAME_MS
                continue
            self.buf += frame
            if speech:
                self.silence_ms = 0.0
                self.speech_ms += FRAME_MS
            else:
                self.silence_ms += FRAME_MS
            length = len(self.buf) / 32
            if self.silence_ms >= SILENCE_END_MS or length >= MAX_UTTERANCE_MS:
                if self.speech_ms >= MIN_UTTERANCE_MS:
                    out.append((self.start_wall, bytes(self.buf)))
                self.start_wall = None
                self.buf = bytearray()
        self._carry = data[n * hop:]
        self._carry_wall = wall0 + n * FRAME_MS
        return out


class LiveTranscriber:
    """Transcribes a session's live tab audio utterance by utterance and publishes cues."""
    def __init__(self, engine: Any, session: Any, lang: str | None) -> None:
        self.engine, self.session, self.lang = engine, session, lang
        self.track_id = f"live-{session.id}"
        self.cues: list[dict[str, Any]] = []
        self.seg = Segmenter()
        self.q: queue.Queue[tuple[float, bytes] | None] = queue.Queue()
        self.stream = audio_in.stream(session.id)
        self.thread = threading.Thread(target=self._run, name=f"live-asr-{session.id}", daemon=True)
        self.running = False

    def start(self) -> None:
        self.running = True
        self.stream.listeners.append(self._on_chunk)
        self._publish_tracks()
        self.thread.start()

    def stop(self) -> None:
        self.running = False
        if self._on_chunk in self.stream.listeners:
            self.stream.listeners.remove(self._on_chunk)
        self.q.put(None)
        self.thread.join(timeout=30)
        self.save()

    def _on_chunk(self, chunk: audio_in.Chunk) -> None:
        for utt in self.seg.feed(chunk):
            self.q.put(utt)

    def _run(self) -> None:
        while True:
            item = self.q.get()
            if item is None:
                return
            try:
                self._transcribe(*item)
            except Exception as e:  # noqa: BLE001  (keep the live loop alive)
                log.warning("live ASR failed: %s", e)

    def _transcribe(self, start_wall: float, pcm: bytes) -> None:
        from app.ai import runtime
        from app.media.audio import write_wav16

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            path = Path(f.name)
        try:
            write_wav16(path, pcm)
            result = runtime.transcribe(str(path), self.lang, word_timestamps=False, timeout=60)
        finally:
            path.unlink(missing_ok=True)
        new: list[dict[str, Any]] = []
        for s in result.get("segments", []):
            a = self.stream.media_at(start_wall + s["start"] * 1000)
            b = self.stream.media_at(start_wall + s["end"] * 1000)
            if a is None or b is None or not str(s.get("text", "")).strip():
                continue
            cue = {"id": f"{self.track_id}-{len(self.cues) + len(new)}", "startMs": round(a),
                   "endMs": max(round(a) + 300, round(b)), "text": str(s["text"]).strip()}
            new.append(cue)
        if not new:
            return
        self.cues.extend(new)
        self.cues.sort(key=lambda c: c["startMs"])
        self.engine.hub.publish(
            {"type": "session.cueUpdate", "payload": {"sessionId": self.session.id, "trackId": self.track_id,
                                                      "cues": new, "live": True}},
            session_id=self.session.id,
        )
        if len(self.cues) % 20 == 0:
            self.save()

    def _publish_tracks(self) -> None:
        tracks = [t for t in self.session.tracks if t.get("id") != self.track_id]
        tracks.insert(0, {"id": self.track_id, "lang": self.lang or "und", "kind": "whisper",
                          "label": "Live (Whisper)", "cues": list(self.cues)})
        self.session.tracks = tracks
        self.engine.hub.publish({"type": "session.tracks", "payload": {"sessionId": self.session.id,
                                                                       "tracks": tracks}},
                                session_id=self.session.id)

    def save(self) -> None:
        """Store the live cues as a `whisper` track through the normal pipeline (tokens, lemmas)."""
        if not self.cues:
            return
        import json

        from app.subtitles.sessions import ingest_and_store

        events = [{"tStartMs": c["startMs"], "dDurationMs": c["endMs"] - c["startMs"],
                   "segs": [{"utf8": c["text"]}]} for c in self.cues]
        ingest_and_store(self.engine, self.session.media.mediaId,
                         {"format": "json3", "lang": self.lang, "kind": "whisper", "label": "Whisper (live)",
                          "body": json.dumps({"events": events}, ensure_ascii=False)},
                         self.track_id)


_live: dict[str, LiveTranscriber] = {}
_lock = threading.Lock()


def start(engine: Any, session: Any, lang: str | None) -> LiveTranscriber:
    """Start (or return the running) live transcriber for a session."""
    with _lock:
        cur = _live.get(session.id)
        if cur and cur.running:
            return cur
        lt = LiveTranscriber(engine, session, lang)
        _live[session.id] = lt
    lt.start()
    return lt


def stop(session_id: str) -> int:
    """Stop live transcription for a session; returns how many cues it produced."""
    with _lock:
        lt = _live.pop(session_id, None)
    if lt is None:
        return 0
    lt.stop()
    if lt.cues:
        try:
            queue_full_transcribe(lt.engine, lt.session.media.mediaId, lt.lang)
        except Exception:
            log.exception("could not queue the whole-episode transcription")
    return len(lt.cues)


def queue_full_transcribe(engine: Any, media_id: str, lang: str | None) -> str | None:
    """After live subtitles: transcribe the whole episode properly once a video file of it is on this computer
    (the media itself or a linked download). Live cues are rough (short chunks, no lookahead); the full pass
    replaces them for rewatching. Returns the job id, or None when there is no file or it was done/queued."""
    from pathlib import Path

    from app.media.identity import group

    for mid in [media_id, *[g for g in group(engine, media_id) if g != media_id]]:
        row = engine.db.query_one("SELECT local_path FROM media WHERE id=?", (mid,))
        if not (row and row["local_path"] and Path(row["local_path"]).is_file()):
            continue
        if engine.db.query_one("SELECT id FROM subtitle_track WHERE id=?", (f"{mid}-whisper",)) or engine.db.query_one(
                "SELECT id FROM job WHERE media_id=? AND kind='transcribe' AND status IN ('queued','running')", (mid,)):
            return None
        return str(engine.jobs.enqueue("transcribe", {"mediaId": mid, "lang": lang}, media_id=mid).id)
    return None


def status(session_id: str) -> dict[str, Any]:
    """Whether live transcription runs for a session, and its cue count."""
    lt = _live.get(session_id)
    return {"running": bool(lt and lt.running), "cues": len(lt.cues) if lt else 0}
