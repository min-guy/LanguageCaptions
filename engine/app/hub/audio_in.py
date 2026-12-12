"""5E: incoming tab audio (16 kHz mono s16le PCM) per session, for live transcription / alignment (6D–6F).

Chunks arrive with the wall-clock time of their first sample. The last `MAX_SECONDS` are kept; listeners
(live Whisper, auto-sync) get every chunk as it arrives.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

SAMPLE_RATE = 16000
MAX_SECONDS = 600


@dataclass
class Chunk:
    start_wall_ms: float
    pcm: bytes

    @property
    def duration_ms(self) -> float:
        return len(self.pcm) / 2 / SAMPLE_RATE * 1000


@dataclass
class AudioIn:
    chunks: deque[Chunk] = field(default_factory=deque)
    total_bytes: int = 0
    listeners: list[Callable[[Chunk], None]] = field(default_factory=list)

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
    with _lock:
        return _streams.setdefault(session_id, AudioIn())


def drop(session_id: str) -> None:
    with _lock:
        _streams.pop(session_id, None)
