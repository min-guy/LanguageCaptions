"""Download strategy 3 (§A6.5, A12.3 D1–D4): segments fetched *in the video's frame* by the extension (same
cookies/origin/referer; AES-128 is decrypted there with WebCrypto using the in-frame key), sent here one by one.

The engine never hands ffmpeg a remote playlist (D1): it strips disguise prefixes (MPEG-TS sync byte / fMP4
boxes), writes clean local segments, concatenates them and lets ffmpeg only remux into MP4.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from app.contracts import MediaRef

MAX_SEGMENT = 64 * 1024 * 1024
MAX_SEGMENTS = 20_000
_BOXES = (b"ftyp", b"styp", b"moof", b"moov", b"sidx")
KEEP_UNFINISHED_DAYS = 14
_TRACK = re.compile(r"^(v|a|s\d{1,2})$")  # v = video (the main playlist), a = separate audio, sN = subtitles


def strip_prefix(data: bytes) -> bytes:
    """Drop junk bytes before the real media (segments disguised as images etc.)."""
    head = min(len(data), 8192)
    for i in range(head):
        if data[i] == 0x47 and len(data) > i + 376 and data[i + 188] == 0x47 and data[i + 376] == 0x47:
            return data[i:]
    best = -1
    for box in _BOXES:
        j = data.find(box, 4, head + 4)
        if j >= 4 and (best < 0 or j < best):
            best = j
    if best >= 4 and int.from_bytes(data[best - 4:best], "big") >= 8:
        return data[best - 4:]
    return data


def _root(engine: Any) -> Path:
    from app.media.downloads import downloads_dir

    d = downloads_dir(engine) / ".ingest"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _dir(engine: Any, ingest_id: str) -> Path:
    if not ingest_id.isalnum():
        raise ValueError("bad ingest id")
    d = _root(engine) / ingest_id
    if not d.is_dir():
        raise KeyError(ingest_id)
    return d


def begin(engine: Any, *, page_url: str | None, link_to: str | None, title: str | None, segments: int,
          has_init: bool, tracks: list[dict[str, Any]] | None = None) -> tuple[str, str, dict[str, str]]:
    """Start an in-frame download, or continue the unfinished one of the same page and stream.

    `segments`/`has_init` describe the video playlist (track "v"). `tracks` adds the playlists the site keeps
    separate: `{"id": "a", "segments", "hasInit"}` for the audio, `{"id": "s0", "segments", "lang", "name"}` for
    each subtitle track (WebVTT segments).

    Returns (ingest_id, media_id, track ids): the engine's id for each requested track id (subtitles in languages
    the user neither studies nor reads get none and are not fetched). They differ when a
    resumed download's subtitle tracks changed (the site lists other ones, or one failed to load last time):
    subtitle tracks are matched by language, name and length, not by position, and new ones get fresh ids, so
    whatever subtitles arrived before are kept and the rest is fetched now."""
    from app.media.downloads import _wanted_langs, norm_lang, url_media_id

    if not 0 < segments <= MAX_SEGMENTS:
        raise ValueError("segment count out of range")
    extra: dict[str, dict[str, Any]] = {}
    for t in tracks or []:
        tid = str(t.get("id") or "")
        if not _TRACK.match(tid) or tid == "v" or tid in extra or not 0 < int(t.get("segments") or 0) <= MAX_SEGMENTS:
            raise ValueError(f"bad track {tid!r}")
        extra[tid] = {"segments": int(t["segments"]), "init": bool(t.get("hasInit")),
                      "lang": (str(t.get("lang") or "")[:35] or None), "name": (str(t.get("name") or "")[:80] or None)}
    # Same rule as every other download: subtitles in the languages you study or read, or of unknown language.
    # The rest get no id, so the extension never fetches them.
    wanted = set(_wanted_langs(engine))
    for tid in [k for k, t in extra.items() if k.startswith("s")]:
        lang = norm_lang(extra[tid]["lang"]) or norm_lang(extra[tid]["name"])
        if lang and lang not in wanted:
            del extra[tid]
    _drop_stale(engine)
    page = _page(page_url)
    if page:  # the same stream of the same page stopped half way (tab closed, network gone): continue it
        for old in _unfinished_meta(engine):
            m = old["meta"]
            old_audio = (m.get("tracks") or {}).get("a")
            new_audio = extra.get("a")
            if (_page(m.get("pageUrl")) == page and m["segments"] == segments and m["init"] == has_init
                    and _shape(old_audio) == _shape(new_audio)):
                return old["id"], m["mediaId"], _merge_subtitles(old["dir"], m, extra)
    ingest_id = uuid.uuid4().hex
    media_id = url_media_id((page_url or ingest_id) + "#ingest")
    d = _root(engine) / ingest_id
    d.mkdir()
    (d / "meta.json").write_text(json.dumps({"segments": segments, "init": has_init, "mediaId": media_id,
                                             "linkTo": link_to, "pageUrl": page_url, "title": title,
                                             "tracks": extra}))
    return ingest_id, media_id, {k: k for k in extra}


def _shape(t: dict[str, Any] | None) -> tuple[int, bool] | None:
    return (t["segments"], t["init"]) if t else None


def _merge_subtitles(d: Path, meta: dict[str, Any], requested: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Map the requested subtitle tracks onto a resumed download's (same language + name + length = same track);
    add the new ones under unused ids. Tracks no longer offered stay: if they are complete they're still saved."""
    have: dict[str, dict[str, Any]] = dict(meta.get("tracks") or {})
    ident = lambda t: (t.get("lang"), t.get("name"), t["segments"], t["init"])
    mapping: dict[str, str] = {"a": "a"} if "a" in requested else {}
    taken: set[str] = set()
    for rid, t in requested.items():
        if rid == "a":
            continue
        same = next((k for k, v in have.items() if k.startswith("s") and k not in taken and ident(v) == ident(t)),
                    None)
        if same is None:
            free = next((f"s{n}" for n in range(100) if f"s{n}" not in have), None)
            if free is None:
                continue  # no room: this subtitle is skipped (the extension leaves out unmapped tracks)
            have[free] = t
            same = free
        taken.add(same)
        mapping[rid] = same
    if have != (meta.get("tracks") or {}):
        (d / "meta.json").write_text(json.dumps({**meta, "tracks": have}))
    return mapping


def _page(url: str | None) -> str:
    return (url or "").split("#", 1)[0]


def _unfinished_meta(engine: Any) -> list[dict[str, Any]]:
    out = []
    for d in _root(engine).iterdir():
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not meta.get("finished"):
            out.append({"id": d.name, "dir": d, "meta": meta})
    return out


def _drop_stale(engine: Any) -> None:
    """Partial downloads nobody came back to within KEEP_UNFINISHED_DAYS are thrown away."""
    cutoff = time.time() - KEEP_UNFINISHED_DAYS * 86400
    for d in _root(engine).iterdir():
        try:
            if max((p.stat().st_mtime for p in d.rglob("*")), default=d.stat().st_mtime) < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


def received(engine: Any, ingest_id: str) -> dict[str, list[int]]:
    """Segment indexes already stored, per track (-1 = init segment): what a resumed download can skip."""
    d = _dir(engine, ingest_id)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    out: dict[str, list[int]] = {}
    for tid in ["v", *(meta.get("tracks") or {})]:
        t, td = _track(meta, d, tid)
        gaps = set(_gaps(t, td))
        have = [i for i in ([-1] if t["init"] else []) + list(range(t["segments"])) if i not in gaps]
        if have:
            out[tid] = have
    return out


def unfinished(engine: Any) -> list[dict[str, Any]]:
    """Partial in-page downloads that can still be resumed (by opening their page again)."""
    out = []
    for u in _unfinished_meta(engine):
        m = u["meta"]
        total = m["segments"] + sum(t["segments"] for t in (m.get("tracks") or {}).values())
        done = sum(len([i for i in v if i >= 0]) for v in received(engine, u["id"]).values())
        out.append({"ingestId": u["id"], "pageUrl": m.get("pageUrl"), "title": m.get("title"),
                    "mediaId": m["mediaId"], "done": done, "total": total})
    return out


def _track(meta: dict[str, Any], d: Path, track: str) -> tuple[dict[str, Any], Path]:
    if track == "v":
        return {"segments": meta["segments"], "init": meta["init"]}, d
    t = (meta.get("tracks") or {}).get(track)
    if t is None:
        raise ValueError(f"unknown track {track!r}")
    return t, d / track


def put(engine: Any, ingest_id: str, index: int, data: bytes, track: str = "v") -> int:
    """index -1 = init segment (fMP4 EXT-X-MAP); 0..n-1 = media segments."""
    d = _dir(engine, ingest_id)
    t, td = _track(json.loads((d / "meta.json").read_text(encoding="utf-8")), d, track)
    if not -1 <= index < t["segments"] or (index == -1 and not t["init"]):
        raise ValueError("segment index out of range")
    if len(data) > MAX_SEGMENT:
        raise ValueError("segment too large")
    clean = data if track.startswith("s") else strip_prefix(data)
    td.mkdir(exist_ok=True)
    name = "init.seg" if index < 0 else f"{index:06d}.seg"
    (td / name).write_bytes(clean)
    return len(clean)


def _gaps(t: dict[str, Any], td: Path) -> list[int]:
    out = [i for i in range(t["segments"]) if not (td / f"{i:06d}.seg").exists()]
    if t["init"] and not (td / "init.seg").exists():
        out.insert(0, -1)
    return out


def missing(engine: Any, ingest_id: str) -> list[int]:
    """Segment indexes of the video and audio not received yet (-1 = init segment). Subtitle tracks are optional:
    an incomplete one is left out of the result instead of blocking the video."""
    d = _dir(engine, ingest_id)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    out = _gaps(*_track(meta, d, "v"))
    if "a" in (meta.get("tracks") or {}):
        out += _gaps(*_track(meta, d, "a"))
    return out


def abort(engine: Any, ingest_id: str) -> None:
    """Throw away a partial in-frame download."""
    shutil.rmtree(_dir(engine, ingest_id), ignore_errors=True)


def finish(engine: Any, ingest_id: str) -> tuple[str, str]:
    """All segments in → enqueue the local assemble/remux job. Returns (media_id, job_id)."""
    gaps = missing(engine, ingest_id)
    if gaps:
        raise ValueError(f"{len(gaps)} segments missing (first: {gaps[0]})")
    d = _dir(engine, ingest_id)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    media_id = meta["mediaId"]
    (d / "meta.json").write_text(json.dumps({**meta, "finished": True}))  # no longer resumable: the job owns it
    engine.media.upsert(MediaRef(mediaId=media_id, source="local", url=meta.get("pageUrl") or None,
                                 title=meta.get("title") or meta.get("pageUrl") or "Saved stream"), None)
    job = engine.jobs.enqueue("ingest", {"ingestId": ingest_id, "mediaId": media_id, "linkTo": meta.get("linkTo")},
                              media_id=media_id)
    return media_id, str(job.id)


def _join(td: Path, raw: Path, progress: Any, lo: float, hi: float) -> Path:
    parts = ([td / "init.seg"] if (td / "init.seg").exists() else []) + sorted(td.glob("[0-9]*.seg"))
    with raw.open("wb") as f:
        for i, p in enumerate(parts):
            f.write(p.read_bytes())
            if i % 50 == 0:
                progress(lo + (hi - lo) * i / max(1, len(parts)), "Joining segments")
    return raw


def merge_webvtt(parts: list[bytes]) -> str:
    """Join segmented WebVTT (HLS subtitles) into one file.

    Each segment may carry `X-TIMESTAMP-MAP=MPEGTS:…,LOCAL:…`; cue times are shifted to the first segment's
    mapping (as yt-dlp does), so they line up with the video, which starts at 0. Cues repeated across segment
    boundaries are kept once."""
    from yt_dlp import webvtt  # type: ignore[import-untyped]

    out = ["WEBVTT", ""]
    base: tuple[int, int] | None = None
    seen: set[tuple[int, int, str]] = set()
    for raw in parts:
        adjust = 0
        for block in webvtt.parse_fragment(raw):
            if isinstance(block, webvtt.Magic):
                mpegts, local = block.mpegts or 0, block.local or 0
                if base is None:
                    base = (mpegts, local)
                else:
                    adjust = (mpegts - base[0]) - (local - base[1])  # both in 90 kHz units
            elif isinstance(block, webvtt.CueBlock):
                start, end = block.start + adjust, block.end + adjust
                key = (start, end, block.text)
                if key in seen:
                    continue
                seen.add(key)
                out += [f"{webvtt._format_ts(start)} --> {webvtt._format_ts(end)}", block.text, ""]
    return "\n".join(out)


def _subtitles(meta: dict[str, Any], d: Path, out: Path) -> list[Path]:
    """Complete subtitle tracks → `<video stem>.<lang>.vtt` next to the video (picked up as sidecars)."""
    import logging

    from app.media.downloads import norm_lang

    written: list[Path] = []
    for tid, t in sorted((meta.get("tracks") or {}).items()):
        td = d / tid
        if not tid.startswith("s") or _gaps(t, td):
            continue
        try:
            text = merge_webvtt([p.read_bytes() for p in sorted(td.glob("[0-9]*.seg"))])
        except Exception as e:  # noqa: BLE001 — a broken subtitle track never fails the video
            logging.getLogger("lla.downloads").warning("subtitle track %s not saved: %s", tid, e)
            continue
        if "-->" not in text:
            continue
        lang = norm_lang(t.get("lang")) or "und"
        f = out.with_name(f"{out.stem}.{lang}.vtt")
        n = 2
        while f.exists() or f in written:
            f = out.with_name(f"{out.stem}.{lang}.{n}.vtt")
            n += 1
        f.write_text(text, encoding="utf-8")
        written.append(f)
    return written


def assemble(engine: Any, ingest_id: str, out: Path, progress: Any) -> Path:
    """Join the segments and remux them into an MP4 (adding the separate audio track and subtitle sidecars when
    the site keeps them apart)."""
    from app.media.transcode import ffmpeg_bin

    d = _dir(engine, ingest_id)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    video = _join(d, d / "stream.raw", progress, 0.0, 0.4)
    inputs = ["-i", str(video)]
    maps = ["-map", "0:v:0?", "-map", "0:a:0?"]
    if "a" in (meta.get("tracks") or {}):
        audio = _join(d / "a", d / "audio.raw", progress, 0.4, 0.6)
        inputs += ["-i", str(audio)]
        maps = ["-map", "0:v:0", "-map", "1:a:0"]
    progress(0.65, "Remuxing")
    r = subprocess.run([ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *inputs, *maps,
                        "-c", "copy", "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600, check=False)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 1024:
        out.unlink(missing_ok=True)
        raise RuntimeError(f"remux failed: {r.stderr[-300:]}")
    _subtitles(meta, d, out)
    shutil.rmtree(d, ignore_errors=True)
    return out


def ingest_job(engine: Any, payload: dict[str, Any], progress: Any) -> dict[str, Any]:
    """Ingest job: assemble, store, link to the online item, process."""
    from app.media.downloads import downloads_dir
    from app.media.identity import link
    from app.media.library import process_media

    media_id = payload["mediaId"]
    path = assemble(engine, payload["ingestId"], downloads_dir(engine) / f"{media_id}.mp4",
                    lambda f, m: progress(0.9 * f, m))
    engine.db.execute("UPDATE media SET local_path=? WHERE id=?", (str(path), media_id))
    if payload.get("linkTo") and engine.media.get(payload["linkTo"]):
        link(engine, media_id, payload["linkTo"], "offline_copy")
    result = process_media(engine, media_id, path, progress=lambda f, m: progress(0.9 + 0.1 * f, m))
    return {"path": str(path), **result}


def start_ingest(engine: Any, req: Any) -> tuple[str, str]:
    """DownloadRequest strategy "ingest" is driven by the extension, not this endpoint."""
    raise ValueError("strategy 'ingest' is driven by the extension: use POST /downloads/ingest")
