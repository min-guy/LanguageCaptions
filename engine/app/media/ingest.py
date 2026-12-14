"""Download strategy 3 (§A6.5, A12.3 D1–D4): segments fetched *in the video's frame* by the extension (same
cookies/origin/referer; AES-128 is decrypted there with WebCrypto using the in-frame key), sent here one by one.

The engine never hands ffmpeg a remote playlist (D1): it strips disguise prefixes (MPEG-TS sync byte / fMP4
boxes), writes clean local segments, concatenates them and lets ffmpeg only remux into MP4.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from app.contracts import MediaRef

MAX_SEGMENT = 64 * 1024 * 1024
MAX_SEGMENTS = 20_000
_BOXES = (b"ftyp", b"styp", b"moof", b"moov", b"sidx")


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
          has_init: bool) -> tuple[str, str]:
    """Start an in-frame download; returns (ingest_id, media_id)."""
    from app.media.downloads import url_media_id

    if not 0 < segments <= MAX_SEGMENTS:
        raise ValueError("segment count out of range")
    ingest_id = uuid.uuid4().hex
    media_id = url_media_id((page_url or ingest_id) + "#ingest")
    d = _root(engine) / ingest_id
    d.mkdir()
    (d / "meta.json").write_text(json.dumps({"segments": segments, "init": has_init, "mediaId": media_id,
                                             "linkTo": link_to, "pageUrl": page_url, "title": title}))
    return ingest_id, media_id


def put(engine: Any, ingest_id: str, index: int, data: bytes) -> int:
    """index -1 = init segment (fMP4 EXT-X-MAP); 0..n-1 = media segments."""
    d = _dir(engine, ingest_id)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    if not -1 <= index < meta["segments"] or (index == -1 and not meta["init"]):
        raise ValueError("segment index out of range")
    if len(data) > MAX_SEGMENT:
        raise ValueError("segment too large")
    clean = strip_prefix(data)
    name = "init.seg" if index < 0 else f"{index:06d}.seg"
    (d / name).write_bytes(clean)
    return len(clean)


def missing(engine: Any, ingest_id: str) -> list[int]:
    """Segment indexes not received yet (-1 = init segment)."""
    d = _dir(engine, ingest_id)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    out = [i for i in range(meta["segments"]) if not (d / f"{i:06d}.seg").exists()]
    if meta["init"] and not (d / "init.seg").exists():
        out.insert(0, -1)
    return out


def abort(engine: Any, ingest_id: str) -> None:
    """Throw away a partial in-frame download."""
    shutil.rmtree(_dir(engine, ingest_id), ignore_errors=True)


def finish(engine: Any, ingest_id: str) -> tuple[str, str]:
    """All segments in → enqueue the local assemble/remux job. Returns (media_id, job_id)."""
    gaps = missing(engine, ingest_id)
    if gaps:
        raise ValueError(f"{len(gaps)} segments missing (first: {gaps[0]})")
    meta = json.loads((_dir(engine, ingest_id) / "meta.json").read_text(encoding="utf-8"))
    media_id = meta["mediaId"]
    engine.media.upsert(MediaRef(mediaId=media_id, source="local", url=meta.get("pageUrl") or None,
                                 title=meta.get("title") or meta.get("pageUrl") or "Saved stream"), None)
    job = engine.jobs.enqueue("ingest", {"ingestId": ingest_id, "mediaId": media_id, "linkTo": meta.get("linkTo")},
                              media_id=media_id)
    return media_id, str(job.id)


def assemble(engine: Any, ingest_id: str, out: Path, progress: Any) -> Path:
    """Join the segments and remux them into an MP4."""
    from app.media.transcode import ffmpeg_bin

    d = _dir(engine, ingest_id)
    raw = d / "stream.raw"
    parts = ([d / "init.seg"] if (d / "init.seg").exists() else []) + sorted(d.glob("[0-9]*.seg"))
    with raw.open("wb") as f:
        for i, p in enumerate(parts):
            f.write(p.read_bytes())
            if i % 50 == 0:
                progress(0.6 * i / max(1, len(parts)), "Joining segments")
    progress(0.65, "Remuxing")
    r = subprocess.run([ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", str(raw),
                        "-map", "0:v:0?", "-map", "0:a:0?", "-c", "copy", "-bsf:a", "aac_adtstoasc",
                        "-movflags", "+faststart", str(out)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600, check=False)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 1024:
        out.unlink(missing_ok=True)
        raise RuntimeError(f"remux failed: {r.stderr[-300:]}")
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
