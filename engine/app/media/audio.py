"""Audio extraction for ASR / alignment (16 kHz mono WAV, §A12.3 D2 limits)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from app.media.transcode import MediaToolError, ffmpeg_bin


def extract_wav(src: Path, out: Path, *, start_ms: int | None = None, duration_ms: int | None = None,
                timeout: float = 1800) -> Path:
    """Extract 16 kHz mono WAV from a media file (optionally a time range)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime and start_ms is None:
        return out
    args = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file"]
    if start_ms is not None:
        args += ["-ss", f"{start_ms / 1000:.3f}"]
    args += ["-i", str(src)]
    if duration_ms is not None:
        args += ["-t", f"{duration_ms / 1000:.3f}"]
    args += ["-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out)]
    try:
        subprocess.run(args, capture_output=True, timeout=timeout, check=True)
    except subprocess.CalledProcessError as e:
        raise MediaToolError(f"audio extraction failed: {e.stderr.decode(errors='replace')[-300:]}") from e
    except subprocess.TimeoutExpired as e:
        raise MediaToolError("audio extraction timed out") from e
    return out


def write_wav16(path: Path, pcm16: bytes, sample_rate: int = 16000) -> Path:
    """Write mono 16-bit PCM bytes as a WAV file (the format the ASR backend reads)."""
    import wave

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm16)
    return path
