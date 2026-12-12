"""5E: incoming tab audio (16 kHz mono s16le PCM) per session, for live transcription / alignment (6D–6F).

Chunks arrive with the wall-clock time of their first sample. The last `MAX_SECONDS` are kept; listeners
(live Whisper, auto-sync) get every chunk as it arrives.
"""

from __future__ import annotations

import bisect
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

SAMPLE_RATE = 16000
MAX_SECONDS = 600


@dataclass
class Chunk:
    """One block of tab audio with its wall-clock start."""
    start_wall_ms: float
    pcm: bytes

    @property
    def duration_ms(self) -> float:
        return len(self.pcm) / 2 / SAMPLE_RATE * 1000


@dataclass
class AudioIn:
    """Per-session ring of recent tab audio plus the playback timeline (wall time → media time)."""
    chunks: deque[Chunk] = field(default_factory=deque)
    total_bytes: int = 0
    listeners: list[Callable[[Chunk], None]] = field(default_factory=list)
    # (wall_ms, media_ms, rate, paused), increasing wall time
    timeline: list[tuple[float, float, float, bool]] = field(default_factory=list)

    def media_at(self, wall_ms: float) -> float | None:
        """Media time playing at `wall_ms` (None before the first report or while paused)."""
        if not self.timeline:
            return None
        i = bisect.bisect_right(self.timeline, (wall_ms, float("inf"), 0.0, True)) - 1
        if i < 0:
            return None
        w, m, rate, paused = self.timeline[i]
        if paused:
            return None
        return m + (wall_ms - w) * rate

    def push(self, chunk: Chunk) -> None:
        self.chunks.append(chunk)
        self.total_bytes += len(chunk.pcm)
        while self.total_bytes > MAX_SECONDS * SAMPLE_RATE * 2 and self.chunks:
            self.total_bytes -= len(self.chunks.popleft().pcm)
        for fn in list(self.listeners):
            fn(chunk)

    def seconds(self) -> float:
        return self.total_bytes / 2 / SAMPLE_RATE

    def pcm_between(self, from_wall_ms: float, to_wall_ms: float) -> bytes:
        out = bytearray()
        for c in self.chunks:
            a, b = c.start_wall_ms, c.start_wall_ms + c.duration_ms
            if b <= from_wall_ms or a >= to_wall_ms:
                continue
            s = max(0, int((from_wall_ms - a) / 1000 * SAMPLE_RATE)) * 2
            e = min(len(c.pcm), int((to_wall_ms - a) / 1000 * SAMPLE_RATE) * 2)
            out += c.pcm[s:e]
        return bytes(out)


_lock = threading.Lock()
_streams: dict[str, AudioIn] = {}


def stream(session_id: str) -> AudioIn:
    """The AudioIn of a session (created on first use)."""
    with _lock:
        return _streams.setdefault(session_id, AudioIn())


def log_playback(session_id: str, media_ms: float, rate: float, paused: bool,
                 wall_ms: float | None = None) -> None:
    """Record a playback position so wall-clock audio can be mapped to media time."""
    s = stream(session_id)
    s.timeline.append((wall_ms if wall_ms is not None else time.time() * 1000, media_ms, rate, paused))
    if len(s.timeline) > 20000:
        del s.timeline[:5000]


def drop(session_id: str) -> None:
    """Forget a session's audio and timeline."""
    with _lock:
        _streams.pop(session_id, None)
