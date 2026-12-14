"""Make local media playable in Electron's <video> (§A12.3 D5).

* ffprobe the file → `MediaProbe` (streams, codecs, duration, embedded subtitles).
* `plan_playback` decides: play directly, remux (MKV → MP4), transcode audio only
  (AC3/E-AC3/DTS/TrueHD → AAC) and/or transcode video (HEVC/MPEG-2/… → H.264, NVENC if present).
* `prepare` writes the result into a cache keyed by media id and returns the playable path.

ffmpeg runs as a subprocess with a timeout and `-protocol_whitelist file` (§A12.3 D2).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PLAYABLE_VIDEO = {"h264", "vp8", "vp9", "av1"}
PLAYABLE_AUDIO = {"aac", "mp3", "opus", "vorbis", "flac"}
DIRECT_CONTAINERS = {".mp4", ".m4v", ".webm", ".ogv", ".ogg", ".mov"}
TEXT_SUBTITLE_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"}
BITMAP_SUBTITLE_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}


class MediaToolError(RuntimeError):
    """ffmpeg/ffprobe failed or is missing."""


def ffmpeg_bin() -> str:
    """ffmpeg binary path."""
    path = shutil.which("ffmpeg")
    if not path:
        raise MediaToolError("ffmpeg is not installed (needed for local media)")
    return path


def ffprobe_bin() -> str:
    """ffprobe binary path."""
    path = shutil.which("ffprobe")
    if not path:
        raise MediaToolError("ffprobe is not installed (needed for local media)")
    return path


@dataclass
class SubtitleStream:
    """An embedded subtitle stream of a media file."""
    index: int  # absolute stream index
    sub_index: int  # index among subtitle streams (for -map 0:s:N)
    codec: str
    lang: str | None
    title: str | None
    text: bool
    default: bool = False
    forced: bool = False


@dataclass
class MediaProbe:
    """What ffprobe found: duration, codecs, subtitle streams."""
    path: Path
    duration_ms: int | None
    container: str
    video_codec: str | None
    audio_codec: str | None
    width: int | None = None
    height: int | None = None
    subtitles: list[SubtitleStream] = field(default_factory=list)


@dataclass
class PlaybackPlan:
    """How to play a file: direct, remux or transcode."""
    action: str  # "direct" | "remux" | "transcode"
    video: str  # "copy" | "h264_nvenc" | "libx264" | "none"
    audio: str  # "copy" | "aac" | "none"
    reason: str


def _lang(tags: dict[str, Any]) -> str | None:
    raw = (tags.get("language") or "").lower()
    iso = {
        "jpn": "ja", "kor": "ko", "chi": "zh", "zho": "zh", "vie": "vi", "ger": "de", "deu": "de",
        "rus": "ru", "eng": "en",
    }
    if not raw or raw == "und":
        return None
    return iso.get(raw, raw[:2] if len(raw) == 2 else raw)


def probe(path: Path, timeout: float = 30.0) -> MediaProbe:
    """Run ffprobe on a file."""
    args = [
        ffprobe_bin(), "-v", "error", "-protocol_whitelist", "file",
        "-print_format", "json", "-show_format", "-show_streams", str(path),
    ]
    try:
        res = subprocess.run(args, capture_output=True, timeout=timeout, check=True)
    except subprocess.CalledProcessError as e:
        raise MediaToolError(f"ffprobe failed: {e.stderr.decode(errors='replace')[:300]}") from e
    except subprocess.TimeoutExpired as e:
        raise MediaToolError("ffprobe timed out") from e
    data = json.loads(res.stdout or b"{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    subs: list[SubtitleStream] = []
    for s in streams:
        if s.get("codec_type") != "subtitle":
            continue
        codec = str(s.get("codec_name") or "")
        tags = s.get("tags") or {}
        disp = s.get("disposition") or {}
        subs.append(
            SubtitleStream(
                index=int(s["index"]), sub_index=len(subs), codec=codec, lang=_lang(tags),
                title=tags.get("title"), text=codec in TEXT_SUBTITLE_CODECS,
                default=bool(disp.get("default")), forced=bool(disp.get("forced")),
            )
        )
    dur = fmt.get("duration") or (video or {}).get("duration")
    return MediaProbe(
        path=path,
        duration_ms=int(float(dur) * 1000) if dur else None,
        container=path.suffix.lower(),
        video_codec=(video or {}).get("codec_name"),
        audio_codec=(audio or {}).get("codec_name"),
        width=(video or {}).get("width"),
        height=(video or {}).get("height"),
        subtitles=subs,
    )


_NVENC: bool | None = None


def nvenc_available() -> bool:
    """Whether ffmpeg can use NVENC."""
    global _NVENC
    if _NVENC is None:
        try:
            out = subprocess.run(
                [ffmpeg_bin(), "-hide_banner", "-encoders"], check=False, capture_output=True,
                timeout=10,
            ).stdout.decode(errors="replace")
            _NVENC = "h264_nvenc" in out and shutil.which("nvidia-smi") is not None
        except (MediaToolError, subprocess.SubprocessError, OSError):
            _NVENC = False
    return _NVENC


def plan_playback(p: MediaProbe, *, nvenc: bool | None = None) -> PlaybackPlan:
    """Decide direct play / remux / transcode for the Electron player."""
    v_ok = p.video_codec is None or p.video_codec in PLAYABLE_VIDEO
    a_ok = p.audio_codec is None or p.audio_codec in PLAYABLE_AUDIO
    video = "none" if p.video_codec is None else "copy"
    audio = "none" if p.audio_codec is None else "copy"
    reasons: list[str] = []
    if not v_ok:
        video = "h264_nvenc" if (nvenc if nvenc is not None else nvenc_available()) else "libx264"
        reasons.append(f"video {p.video_codec} → H.264 ({video})")
    if not a_ok:
        audio = "aac"
        reasons.append(f"audio {p.audio_codec} → AAC")
    if v_ok and a_ok and p.container in DIRECT_CONTAINERS:
        return PlaybackPlan("direct", video, audio, "codecs and container are supported")
    if v_ok and a_ok:
        return PlaybackPlan("remux", video, audio, f"remux {p.container} → MP4")
    return PlaybackPlan("transcode", video, audio, "; ".join(reasons))


def cache_path(cache_dir: Path, media_id: str) -> Path:
    """Cache file for a transcoded media item."""
    return cache_dir / f"{media_id}.mp4"


def prepare(
    src: Path,
    media_id: str,
    cache_dir: Path,
    *,
    plan: PlaybackPlan | None = None,
    progress: Callable[[float], None] | None = None,
    timeout: float = 6 * 3600,
) -> Path:
    """Return a path the player can open, remuxing/transcoding into the cache when needed."""
    p = probe(src)
    plan = plan or plan_playback(p)
    if plan.action == "direct":
        return src
    out = cache_path(cache_dir, media_id)
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime and out.stat().st_size > 0:
        return out
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part.mp4")
    args = [
        ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-protocol_whitelist", "file",
        "-i", str(src), "-map", "0:v:0?", "-map", "0:a:0?", "-sn", "-dn",
    ]
    if plan.video == "copy":
        args += ["-c:v", "copy"]
    elif plan.video == "h264_nvenc":
        args += ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", "-pix_fmt", "yuv420p"]
    elif plan.video == "libx264":
        args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p"]
    if plan.audio == "copy":
        args += ["-c:a", "copy"]
    elif plan.audio == "aac":
        args += ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    args += ["-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(tmp)]
    total = p.duration_ms or 0
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if progress and total and line.startswith("out_time_ms="):
                try:
                    progress(min(1.0, int(line.split("=", 1)[1]) / 1000 / total))
                except ValueError:
                    pass
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired as e:
        proc.kill()
        raise MediaToolError("ffmpeg timed out") from e
    if proc.returncode != 0:
        err = proc.stderr.read() if proc.stderr else ""
        tmp.unlink(missing_ok=True)
        if plan.video == "h264_nvenc":  # NVENC can fail (driver, session limits): retry on CPU
            return prepare(src, media_id, cache_dir,
                           plan=PlaybackPlan(plan.action, "libx264", plan.audio, plan.reason),
                           progress=progress, timeout=timeout)
        raise MediaToolError(f"ffmpeg failed: {err[-400:]}")
    tmp.replace(out)
    return out


def extract_subtitle(src: Path, stream: SubtitleStream, timeout: float = 120.0) -> tuple[str, str]:
    """Extract one embedded text subtitle stream. Returns (format, body)."""
    fmt = "ass" if stream.codec in ("ass", "ssa") else "srt"
    args = [
        ffmpeg_bin(), "-hide_banner", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
        "-i", str(src), "-map", f"0:s:{stream.sub_index}", "-f", fmt, "-",
    ]
    try:
        res = subprocess.run(args, capture_output=True, timeout=timeout, check=True)
    except subprocess.CalledProcessError as e:
        raise MediaToolError(f"subtitle extraction failed: {e.stderr.decode(errors='replace')[:300]}") from e
    except subprocess.TimeoutExpired as e:
        raise MediaToolError("subtitle extraction timed out") from e
    return fmt, res.stdout.decode("utf-8", errors="replace")
