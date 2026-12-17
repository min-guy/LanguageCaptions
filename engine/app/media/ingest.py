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
_TRACK = re.compile(r"^(v|a\d?|s\d{1,2})$")  # v = video, a/a1..a9 = audio tracks, sN = subtitles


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


def _write_sample_aes(track_dir: Path, sa: dict[str, Any]) -> None:
    """Write a local VOD playlist + key files for a SAMPLE-AES track so ffmpeg can decrypt it offline."""
    import base64

    pl = sa.get("playlist")
    keys = sa.get("keys")
    if not isinstance(pl, str) or not pl.lstrip().startswith("#EXTM3U") or len(pl) > 4 * 1024 * 1024:
        raise ValueError("bad sampleAes playlist")
    if not isinstance(keys, dict) or len(keys) > 64:
        raise ValueError("bad sampleAes keys")
    track_dir.mkdir(parents=True, exist_ok=True)
    for name, b64 in keys.items():
        if not isinstance(name, str) or not re.fullmatch(r"k\d+\.bin", name) or not isinstance(b64, str):
            raise ValueError(f"bad sampleAes key {name!r}")
        raw = base64.b64decode(b64, validate=True)
        if not 0 < len(raw) <= 64:
            raise ValueError(f"bad sampleAes key length for {name!r}")
        (track_dir / name).write_bytes(raw)
    (track_dir / "playlist.m3u8").write_text(pl, encoding="utf-8")


def begin(engine: Any, *, page_url: str | None, link_to: str | None, title: str | None, segments: int,
          has_init: bool, tracks: list[dict[str, Any]] | None = None,
          capture: bool = False, key: str | None = None,
          duration: float | None = None, player: bool = False,
          sample_aes: dict[str, Any] | None = None,
          webm: bool = False) -> tuple[str, str, dict[str, str]]:
    """Start an in-frame download, or continue the unfinished one of the same page and stream.

    `segments`/`has_init` describe the video playlist (track "v"). `tracks` adds the playlists the site keeps
    separate: `{"id": "a", "segments", "hasInit"}` for the audio, `{"id": "s0", "segments", "lang", "name"}` for
    each subtitle track (WebVTT segments), or with `"format": "vtt"|"srt"|"ass"` and one segment, a whole
    subtitle file the page lists. `player`: the playlists came from the page's player (hls.js, whose own playlists
    can be unreadable), so a stopped one is continued through the player, never from the stream's URL.

    Returns (ingest_id, media_id, track ids): the engine's id for each requested track id (subtitles in languages
    the user neither studies nor reads get none and are not fetched). They differ when a
    resumed download's subtitle tracks changed (the site lists other ones, or one failed to load last time):
    subtitle tracks are matched by language, name and length, not by position, and new ones get fresh ids, so
    whatever subtitles arrived before are kept and the rest is fetched now.

    `capture`: the chunks a page's player appended to its MediaSource (see app/media/fmp4.py), numbered in the
    order they arrived; how many there will be isn't known up front. Track "v" is the video SourceBuffer, "a" the
    audio one, "sN" a subtitle file the page lists. A stopped capture of the same page and stream (`key`) is
    continued: the extension asks for the times it doesn't have yet (`covered`)."""
    from app.media.downloads import _wanted_langs, norm_lang, url_media_id

    if capture:
        return _begin_capture(engine, page_url=page_url, link_to=link_to, title=title, tracks=tracks or [],
                              key=key, duration=duration, webm=webm)

    if not 0 < segments <= MAX_SEGMENTS:
        raise ValueError("segment count out of range")
    extra: dict[str, dict[str, Any]] = {}
    track_sa: dict[str, dict[str, Any]] = {}
    for t in tracks or []:
        tid = str(t.get("id") or "")
        if not _TRACK.match(tid) or tid == "v" or tid in extra or not 0 < int(t.get("segments") or 0) <= MAX_SEGMENTS:
            raise ValueError(f"bad track {tid!r}")
        extra[tid] = {"segments": int(t["segments"]), "init": bool(t.get("hasInit")),
                      "lang": (str(t.get("lang") or "")[:35] or None), "name": (str(t.get("name") or "")[:80] or None)}
        if t.get("format") is not None:
            if not tid.startswith("s") or t["format"] not in ("vtt", "srt", "ass") or extra[tid]["segments"] != 1:
                raise ValueError(f"bad subtitle file track {tid!r}")
            extra[tid]["format"] = t["format"]
        if isinstance(t.get("sampleAes"), dict):
            if not tid.startswith("a"):
                raise ValueError(f"sampleAes only supported on video/audio, not {tid!r}")
            extra[tid]["sampleAes"] = True
            track_sa[tid] = t["sampleAes"]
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
    try:
        if sample_aes is not None:
            _write_sample_aes(d, sample_aes)
        for tid, sa in track_sa.items():
            _write_sample_aes(d / tid, sa)
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise
    (d / "meta.json").write_text(json.dumps({"segments": segments, "init": has_init, "mediaId": media_id,
                                             "linkTo": link_to, "pageUrl": page_url, "title": title,
                                             "tracks": extra, **({"player": True} if player else {}),
                                             **({"sampleAes": True} if sample_aes is not None else {})}))
    return ingest_id, media_id, {k: k for k in extra}


def _begin_capture(engine: Any, *, page_url: str | None, link_to: str | None, title: str | None,
                   tracks: list[dict[str, Any]], key: str | None,
                   duration: float | None, webm: bool = False) -> tuple[str, str, dict[str, str]]:
    from app.media.downloads import _wanted_langs, norm_lang, url_media_id

    extra: dict[str, dict[str, Any]] = {}
    for t in tracks:
        tid = str(t.get("id") or "")
        if tid == "a":
            extra["a"] = {"segments": 0, "init": False}
        elif re.fullmatch(r"s\d{1,2}", tid) and tid not in extra:
            fmt = str(t.get("format") or "")
            if fmt not in ("vtt", "srt", "ass"):
                raise ValueError(f"subtitle format {fmt!r} can't be saved")
            extra[tid] = {"segments": 1, "init": False, "lang": (str(t.get("lang") or "")[:35] or None),
                          "name": (str(t.get("name") or "")[:80] or None), "format": fmt}
        else:
            raise ValueError(f"bad track {tid!r}")
    wanted = set(_wanted_langs(engine))
    for tid in [k for k in extra if k.startswith("s")]:
        lang = norm_lang(extra[tid]["lang"]) or norm_lang(extra[tid]["name"])
        if not lang or lang not in wanted:  # unknown languages too: pages list many
            del extra[tid]
    _drop_stale(engine)
    page = _page(page_url)
    if page and key:
        for old in _unfinished_meta(engine):
            m = old["meta"]
            if m.get("capture") and _page(m.get("pageUrl")) == page and m.get("key") == key \
                    and ("a" in (m.get("tracks") or {})) == ("a" in extra):
                return old["id"], m["mediaId"], _merge_subtitles(old["dir"], m, extra)
    ingest_id = uuid.uuid4().hex
    media_id = url_media_id((page_url or ingest_id) + "#capture")
    d = _root(engine) / ingest_id
    d.mkdir()
    (d / "meta.json").write_text(json.dumps({"segments": 0, "init": False, "capture": True, "key": key,
                                             "duration": duration, "mediaId": media_id, "linkTo": link_to,
                                             "pageUrl": page_url, "title": title, "tracks": extra,
                                             **({"webm": True} if webm else {})}))
    return ingest_id, media_id, {k: k for k in extra}


def _capture_dirs(d: Path, meta: dict[str, Any]) -> list[tuple[str, Path]]:
    """The video and audio tracks of a capture (subtitles are files, not chunks)."""
    return [("v", d), *[(k, d / k) for k in meta.get("tracks") or {} if k == "a"]]


def covered(engine: Any, ingest_id: str) -> list[list[float]]:
    """Times (seconds, the stream's own clock) a capture has in both video and audio. Cached by chunk count."""
    from app.media import fmp4

    d = _dir(engine, ingest_id)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    if not meta.get("capture"):
        return []
    files = {tid: sorted(td.glob("[0-9]*.seg")) for tid, td in _capture_dirs(d, meta)}
    n = sum(len(f) for f in files.values())
    cache = meta.get("coveredCache") or {}
    if cache.get("n") == n:
        return list(cache["ranges"])
    out: list[list[float]] | None = None
    for f in files.values():
        tr = fmp4.read_chunks(p.read_bytes() for p in f)
        r = [list(x) for x in fmp4.ranges(tr)]
        out = r if out is None else fmp4.intersect(out, r)
    ranges = out or []
    (d / "meta.json").write_text(json.dumps({**meta, "coveredCache": {"n": n, "ranges": ranges}}))
    return ranges


def _shape(t: dict[str, Any] | None) -> tuple[int, bool] | None:
    return (t["segments"], t["init"]) if t else None


def _merge_subtitles(d: Path, meta: dict[str, Any], requested: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Map the requested subtitle tracks onto a resumed download's (same language + name + length = same track);
    add the new ones under unused ids. Tracks no longer offered stay: if they are complete they're still saved."""
    have: dict[str, dict[str, Any]] = dict(meta.get("tracks") or {})
    ident = lambda t: (t.get("lang"), t.get("name"), t["segments"], t["init"])
    mapping: dict[str, str] = {k: k for k in requested if k.startswith("a")}
    taken: set[str] = set()
    for rid, t in requested.items():
        if rid.startswith("a"):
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
    if meta.get("capture"):  # chunk numbers stored per track: a resumed capture numbers on from the highest
        for tid in ["v", *(meta.get("tracks") or {})]:
            td = d if tid == "v" else d / tid
            have = sorted(int(p.stem) for p in td.glob("[0-9]*.seg"))
            if have:
                out[tid] = have
        return out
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
        if m.get("capture"):
            secs = sum(e - s for s, e in covered(engine, u["id"]))
            out.append({"ingestId": u["id"], "pageUrl": m.get("pageUrl"), "title": m.get("title"),
                        "mediaId": m["mediaId"], "done": round(secs), "total": round(m.get("duration") or 0) or 1,
                        "capture": True})
            continue
        total = m["segments"] + sum(t["segments"] for t in (m.get("tracks") or {}).values())
        done = sum(len([i for i in v if i >= 0]) for v in received(engine, u["id"]).values())
        out.append({"ingestId": u["id"], "pageUrl": m.get("pageUrl"), "title": m.get("title"),
                    "mediaId": m["mediaId"], "done": done, "total": total, "player": bool(m.get("player"))})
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
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    t, td = _track(meta, d, track)
    if meta.get("capture"):  # chunks in arrival order, kept exactly as appended
        if not 0 <= index < MAX_SEGMENTS or len(data) > MAX_SEGMENT:
            raise ValueError("chunk index out of range" if len(data) <= MAX_SEGMENT else "segment too large")
        td.mkdir(exist_ok=True)
        (td / f"{index:06d}.seg").write_bytes(data)
        return len(data)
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
    if meta.get("capture"):  # completeness is checked on the captured times when it's assembled
        return [0] if any(not any(td.glob("[0-9]*.seg")) for _tid, td in _capture_dirs(d, meta)) else []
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
    if meta.get("capture") and _page(meta.get("pageUrl")):  # the page is saved: its stalled in-page downloads go
        for old in _unfinished_meta(engine):
            if not old["meta"].get("capture") and _page(old["meta"].get("pageUrl")) == _page(meta.get("pageUrl")):
                shutil.rmtree(old["dir"], ignore_errors=True)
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
        if t.get("format"):  # a whole subtitle file, kept as the site wrote it
            f = td / "000000.seg"
            if f.stat().st_size < 16:
                continue
            lang = norm_lang(t.get("lang")) or norm_lang(t.get("name")) or "und"
            dest = out.with_name(f"{out.stem}.{lang}.{t['format']}")
            n = 2
            while dest.exists() or dest in written:
                dest = out.with_name(f"{out.stem}.{lang}.{n}.{t['format']}")
                n += 1
            shutil.copyfile(f, dest)
            written.append(dest)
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
    from app.media.downloads import norm_lang
    from app.media.transcode import ffmpeg_bin

    d = _dir(engine, ingest_id)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    if meta.get("capture"):
        return _assemble_capture(d, meta, out, progress)
    if meta.get("sampleAes") and (d / "playlist.m3u8").is_file():
        inputs = ["-allowed_extensions", "ALL", "-extension_picky", "0", "-i", str(d / "playlist.m3u8")]
    else:
        video = _join(d, d / "stream.raw", progress, 0.0, 0.4)
        inputs = ["-i", str(video)]
    maps = ["-map", "0:v:0?", "-map", "0:a:0?"]
    meta_args: list[str] = []
    audio_ids = sorted((k for k in (meta.get("tracks") or {}) if k.startswith("a")),
                       key=lambda x: (0 if x == "a" else int(x[1:])))
    kept_audios: list[tuple[str, dict[str, Any]]] = []
    for idx, aid in enumerate(audio_ids):
        ameta = (meta.get("tracks") or {})[aid]
        if aid != "a" and _gaps(ameta, d / aid):
            continue
        if ameta.get("sampleAes") and (d / aid / "playlist.m3u8").is_file():
            inputs += ["-allowed_extensions", "ALL", "-extension_picky", "0", "-i", str(d / aid / "playlist.m3u8")]
        else:
            audio = _join(d / aid, d / f"audio_{aid}.raw", progress, 0.4, 0.6)
            inputs += ["-i", str(audio)]
        kept_audios.append((aid, ameta))
    if kept_audios:
        maps = ["-map", "0:v:0", *[m for i in range(len(kept_audios)) for m in ("-map", f"{i + 1}:a:0")]]
        for i, (_aid, ameta) in enumerate(kept_audios):
            lang = norm_lang(ameta.get("lang")) or norm_lang(ameta.get("name"))
            if lang:
                meta_args += [f"-metadata:s:a:{i}", f"language={lang}"]
    progress(0.65, "Remuxing")
    r = subprocess.run([ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *inputs, *maps,
                        "-c", "copy", "-bsf:a", "aac_adtstoasc", *meta_args, "-movflags", "+faststart", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600, check=False)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 1024:
        out.unlink(missing_ok=True)
        raise RuntimeError(f"remux failed: {r.stderr[-300:]}")
    _subtitles(meta, d, out)
    shutil.rmtree(d, ignore_errors=True)
    return out


def _assemble_capture(d: Path, meta: dict[str, Any], out: Path, progress: Any) -> Path:
    """A capture: each track's chunks put back in time order (app/media/fmp4.py), then muxed. When the player
    changed quality during the capture the video parts don't share one init segment and are re-encoded to the
    best one's size instead of copied."""
    import logging

    from app.media import fmp4
    from app.media.transcode import ffmpeg_bin

    if meta.get("webm"):
        raw = d / "stream.webm"
        with raw.open("wb") as fh:
            for p in sorted(d.glob("[0-9]*.seg")):
                fh.write(p.read_bytes())
        progress(0.55, "Converting captured video")
        r = subprocess.run([ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", str(raw),
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac",
                            "-movflags", "+faststart", str(out)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6 * 3600,
                           check=False)
        if r.returncode != 0 or not out.exists() or out.stat().st_size < 1024:
            out.unlink(missing_ok=True)
            raise RuntimeError(f"mux failed: {r.stderr[-300:]}")
        _capture_subtitles(meta, d, out)
        shutil.rmtree(d, ignore_errors=True)
        return out

    log = logging.getLogger("lla.downloads")
    tracks = [tid for tid, _ in _capture_dirs(d, meta)]
    files: dict[str, list[Path]] = {}
    video_inits: list[fmp4.Init] = []
    for n, tid in enumerate(tracks):
        td = d if tid == "v" else d / tid
        progress(0.5 * n / len(tracks), "Ordering captured fragments")
        joined = fmp4.join(fmp4.read_chunks(p.read_bytes() for p in sorted(td.glob("[0-9]*.seg"))))
        if joined.gaps:
            log.warning("capture %s track %s: %d gaps, first at %.1fs (%.1fs)", d.name, tid, len(joined.gaps),
                        *joined.gaps[0])
        files[tid] = fmp4.write_runs(joined, d / f"{tid}.mp4")
        if tid == "v":
            video_inits = [init for init, _ in joined.runs]
    progress(0.55, "Muxing")
    ff = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error"]
    video = files["v"]
    if len(video) == 1:
        inputs, vcodec = ["-i", str(video[0])], ["-c:v", "copy"]
    else:  # quality changed mid-capture: one stream at the largest size
        lst = d / "v.txt"
        lst.write_text("".join(f"file '{p.name}'\n" for p in video), encoding="utf-8")
        w, h = _size(max(video_inits, key=lambda i: i.pixels).data)
        inputs = ["-f", "concat", "-safe", "0", "-i", str(lst)]
        vcodec = ["-vf", f"scale={w}:{h}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
        progress(0.55, "Re-encoding (the player changed quality during the capture)")
    maps = ["-map", "0:v:0", "-map", "0:a:0?"]
    if "a" in files:
        audio = files["a"]
        if len(audio) > 1:
            (d / "a.txt").write_text("".join(f"file '{p.name}'\n" for p in audio), encoding="utf-8")
            inputs += ["-f", "concat", "-safe", "0", "-i", str(d / "a.txt")]
        else:
            inputs += ["-i", str(audio[0])]
        maps = ["-map", "0:v:0", "-map", "1:a:0"]
    r = subprocess.run([*ff, *inputs, *maps, *vcodec, "-c:a", "copy", "-movflags", "+faststart", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6 * 3600,
                       check=False)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 1024:
        out.unlink(missing_ok=True)
        raise RuntimeError(f"mux failed: {r.stderr[-300:]}")
    _capture_subtitles(meta, d, out)
    shutil.rmtree(d, ignore_errors=True)
    return out


def _capture_subtitles(meta: dict[str, Any], d: Path, out: Path) -> list[Path]:
    """The page's subtitle files that arrived → `<video stem>.<lang>.<ext>` next to the video (picked up as
    sidecars, like a download's)."""
    from app.media.downloads import norm_lang

    written: list[Path] = []
    for tid, t in sorted((meta.get("tracks") or {}).items()):
        f = d / tid / "000000.seg"
        if not tid.startswith("s") or not f.exists() or f.stat().st_size < 16:
            continue
        lang = norm_lang(t.get("lang")) or norm_lang(t.get("name")) or "und"
        dest = out.with_name(f"{out.stem}.{lang}.{t['format']}")
        n = 2
        while dest.exists() or dest in written:
            dest = out.with_name(f"{out.stem}.{lang}.{n}.{t['format']}")
            n += 1
        shutil.copyfile(f, dest)
        written.append(dest)
    return written


def _size(init: bytes) -> tuple[int, int]:
    """Width and height of the video track of an init segment (even numbers, as encoders want)."""
    import struct

    from app.media import fmp4

    moov = next((c, e) for k, _s, c, e in fmp4.boxes(init) if k == "moov")
    trak = next((c, e) for k, _s, c, e in fmp4.boxes(init, *moov) if k == "trak")
    tkhd = next((c, e) for k, _s, c, e in fmp4.boxes(init, *trak) if k == "tkhd")
    w, h = struct.unpack(">II", init[tkhd[1] - 8:tkhd[1]])
    return (w >> 16) // 2 * 2, (h >> 16) // 2 * 2


def ingest_job(engine: Any, payload: dict[str, Any], progress: Any) -> dict[str, Any]:
    """Ingest job: assemble, store, link to the online item, process."""
    from app.media.downloads import _named, downloads_dir
    from app.media.identity import link
    from app.media.library import process_media

    media_id = payload["mediaId"]
    path = assemble(engine, payload["ingestId"], downloads_dir(engine) / f"{media_id}.mp4",
                    lambda f, m: progress(0.9 * f, m))
    path = _named(engine, media_id, path)  # into the library's top folder, named after the video (+ subtitles)
    engine.db.execute("UPDATE media SET local_path=? WHERE id=?", (str(path), media_id))
    if payload.get("linkTo") and engine.media.get(payload["linkTo"]):
        link(engine, media_id, payload["linkTo"], "offline_copy")
    result = process_media(engine, media_id, path, progress=lambda f, m: progress(0.9 + 0.1 * f, m))
    return {"path": str(path), **result}


def start_ingest(engine: Any, req: Any) -> tuple[str, str]:
    """DownloadRequest strategy "ingest" is driven by the extension, not this endpoint."""
    raise ValueError("strategy 'ingest' is driven by the extension: use POST /downloads/ingest")
