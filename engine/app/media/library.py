"""Local media library: import files/folders, process them (probe, subtitles, playback cache),
comprehension scores, watch folders."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from pathlib import Path
from typing import Any

from app.contracts import Comprehension, MediaRef

log = logging.getLogger(__name__)

VIDEO_EXTS = {".mkv", ".mp4", ".m4v", ".webm", ".mov", ".avi", ".ts", ".ogv", ".wmv", ".flv"}
AUDIO_EXTS = {".mp3", ".m4a", ".opus", ".ogg", ".flac", ".wav", ".aac"}
SUB_EXTS = {".srt": "srt", ".ass": "ass", ".ssa": "ass", ".vtt": "vtt", ".ttml": "ttml",
            ".dfxp": "ttml", ".lrc": "lrc", ".sbv": "sbv", ".json3": "json3"}
LANG_HINTS = {
    "ja": "ja", "jp": "ja", "jpn": "ja", "japanese": "ja", "ko": "ko", "kor": "ko", "korean": "ko",
    "zh": "zh", "chi": "zh", "zho": "zh", "chs": "zh", "cht": "zh", "chinese": "zh", "sc": "zh",
    "tc": "zh", "vi": "vi", "vie": "vi", "vietnamese": "vi", "de": "de", "ger": "de", "deu": "de",
    "german": "de", "ru": "ru", "rus": "ru", "russian": "ru", "en": "en", "eng": "en",
    "english": "en",
}
_EP = re.compile(r"(?:\b[Ss](\d{1,2})[ ._-]?[Ee](\d{1,3})\b|\b(?:ep?|episode)[ ._-]?(\d{1,3})\b)", re.IGNORECASE)


def is_media_file(p: Path) -> bool:
    """Whether a path looks like a video/audio file."""
    return p.is_file() and p.suffix.lower() in VIDEO_EXTS | AUDIO_EXTS


def local_media_id(path: Path) -> str:
    """Stable media id for a local file."""
    return "local-" + hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:16]


def parse_title(path: Path) -> tuple[str, str | None]:
    """Title (and episode) guessed from a file name."""
    stem = re.sub(r"[._]+", " ", path.stem)
    stem = re.sub(r"\[[^\]]*\]|\([^)]*(?:1080|720|x26|hevc|web)[^)]*\)", "", stem, flags=re.IGNORECASE)
    m = _EP.search(stem)
    episode = None
    if m:
        episode = f"S{int(m.group(1)):02d}E{int(m.group(2)):02d}" if m.group(1) else f"E{int(m.group(3)):02d}"
    return re.sub(r"\s+", " ", stem).strip(" -") or path.stem, episode


def sidecar_subtitles(video: Path) -> list[tuple[Path, str, str | None]]:
    """Subtitle files next to a video: `<stem>.srt`, `<stem>.ja.srt`, `<stem>.Japanese.ass` …"""
    out: list[tuple[Path, str, str | None]] = []
    try:
        siblings = list(video.parent.iterdir())
    except OSError:
        return out
    for f in siblings:
        fmt = SUB_EXTS.get(f.suffix.lower())
        if not fmt or not f.is_file() or not f.name.startswith(video.stem):
            continue
        middle = f.name[len(video.stem):-len(f.suffix)].strip(".-_ ").lower()
        lang = None
        for part in re.split(r"[.\-_ ]+", middle):
            if part in LANG_HINTS:
                lang = LANG_HINTS[part]
                break
        out.append((f, fmt, lang))
    return sorted(out)


def media_dirs(engine: Any) -> tuple[Path, Path]:
    """Library folders (media, cache)."""
    base = Path(engine.config.data_dir) / "media"
    return base, base / "cache"


# -- import -------------------------------------------------------------------------------------
def register_file(engine: Any, path: Path, lang: str | None = None, title: str | None = None) -> str:
    """Add a local file to the library; returns its media id."""
    path = path.resolve()
    media_id = local_media_id(path)
    t, episode = parse_title(path)
    ref = MediaRef(mediaId=media_id, source="local", title=title or t, episode=episode)
    engine.media.upsert(ref, lang)
    engine.db.execute("UPDATE media SET local_path=? WHERE id=?", (str(path), media_id))
    return media_id


def import_path(engine: Any, path: Path, lang: str | None = None, title: str | None = None) -> list[tuple[str, str]]:
    """Register a file or every media file under a folder and queue `process_media` jobs.

    Returns [(mediaId, jobId)]. Files already processed (same mtime) are skipped.
    """
    path = path.expanduser()
    if not path.exists():
        raise FileNotFoundError(str(path))
    files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if is_media_file(p))
    out: list[tuple[str, str]] = []
    for f in files:
        existing = engine.db.query_one(
            "SELECT id, fingerprint FROM media WHERE local_path=?", (str(f.resolve()),)
        )
        stamp = f"mtime:{int(f.stat().st_mtime)}:{f.stat().st_size}"
        if existing and existing["fingerprint"] == stamp:
            continue
        media_id = register_file(engine, f, lang, title if path.is_file() else None)
        job = engine.jobs.enqueue("process_media", {"mediaId": media_id, "path": str(f)}, media_id=media_id)
        out.append((media_id, str(job.id)))
    return out


def process_media(engine: Any, media_id: str, path: Path, progress: Any = None) -> dict[str, Any]:
    """Probe, extract embedded + sidecar subtitles, run the pipeline, prepare playback."""
    from app.media import transcode
    from app.subtitles.sessions import ingest_and_store, refresh_sessions

    def report(frac: float, msg: str) -> None:
        if progress:
            progress(frac, msg)

    report(0.02, "Probing")
    info = transcode.probe(path)
    if info.duration_ms:
        engine.db.execute("UPDATE media SET duration_ms=? WHERE id=?", (info.duration_ms, media_id))
    sources: list[tuple[str, dict[str, Any]]] = []
    for s in info.subtitles:
        if not s.text:
            continue
        try:
            fmt, body = transcode.extract_subtitle(path, s)
        except transcode.MediaToolError as e:
            log.warning("embedded subtitle %s: %s", s.index, e)
            continue
        sources.append((f"{media_id}-emb{s.index}", {
            "format": fmt, "lang": s.lang, "kind": "human", "body": body,
            "label": s.title or f"Embedded #{s.sub_index + 1}",
        }))
    for f, fmt, lang in sidecar_subtitles(path):
        try:
            body = f.read_text("utf-8-sig", errors="replace")
        except OSError:
            continue
        tid = f"{media_id}-file-{hashlib.sha1(f.name.encode()).hexdigest()[:8]}"
        sources.append((tid, {"format": fmt, "lang": lang, "kind": "user_file", "body": body,
                              "label": f.name}))
    tracks: list[dict[str, Any]] = []
    for i, (tid, upload) in enumerate(sources):
        report(0.1 + 0.6 * i / max(1, len(sources)), f"Subtitles {i + 1}/{len(sources)}")
        if upload["lang"] is None:
            upload.pop("lang")
        try:
            tr = ingest_and_store(engine, media_id, upload, tid)
            tracks.append({"id": tr.id, "lang": tr.lang, "cues": len(tr.cues or [])})
        except ValueError as e:  # SubtitleError
            log.warning("subtitle %s: %s", tid, e)
    report(0.7, "Preparing playback")
    plan = transcode.plan_playback(info)
    playable = str(path)
    if plan.action != "direct":
        _, cache = media_dirs(engine)
        playable = str(transcode.prepare(
            path, media_id, cache, plan=plan,
            progress=lambda f: report(0.7 + 0.29 * f, f"Converting ({plan.reason})"),
        ))
    stamp = f"mtime:{int(path.stat().st_mtime)}:{path.stat().st_size}"
    engine.db.execute("UPDATE media SET fingerprint=? WHERE id=?", (stamp, media_id))
    engine.prefs.set(f"playable:{media_id}", playable)
    refresh_sessions(engine, media_id)
    update_comprehension(engine, media_id)
    return {"tracks": tracks, "playback": plan.action, "playable": playable,
            "bitmapSubtitles": sum(1 for s in info.subtitles if not s.text)}


def playable_path(engine: Any, media_id: str, _copies: bool = True) -> Path | None:
    """File to play for a media item (transcoded cache if needed); for a streamed item with no file of its own,
    that of a downloaded copy linked to it (the copy resolves to the streamed original, which keeps the subtitles)."""
    p = engine.prefs.get(f"playable:{media_id}")
    if p and Path(p).is_file():
        return Path(p)
    row = engine.db.query_one("SELECT local_path FROM media WHERE id=?", (media_id,))
    if row and row["local_path"] and Path(row["local_path"]).is_file():
        return Path(row["local_path"])
    if _copies:
        for c in engine.db.query(
            "SELECT o.id FROM media_alias a JOIN media o ON o.id=a.media_id WHERE a.url_pattern='link:canonical' "
            "AND a.title_norm=? AND o.id != ? ORDER BY o.added_at DESC", (media_id, media_id)):
            if (found := playable_path(engine, c["id"], False)) is not None:
                return found
    return None


# -- comprehension (A8) -------------------------------------------------------------------------
def compute_comprehension(engine: Any, media_id: str) -> Comprehension | None:
    """Share of a media item's words that are known."""
    from app.subtitles.sessions import help_lang_for

    help_lang = help_lang_for(engine)
    tracks = engine.db.query(
        "SELECT t.id, t.lang, COUNT(l.id) AS n FROM subtitle_track t JOIN subtitle_line l "
        "ON l.track_id=t.id WHERE t.media_id=? AND t.lang != ? GROUP BY t.id ORDER BY n DESC",
        (media_id, help_lang),
    )
    if not tracks:
        return None
    rows = engine.db.query("SELECT tokens_json FROM subtitle_line WHERE track_id=?", (tracks[0]["id"],))
    ids: list[int] = []
    for r in rows:
        data = json.loads(r["tokens_json"] or "{}")
        toks = data.get("tokens", []) if isinstance(data, dict) else data
        ids += [t["lemmaId"] for t in toks if t.get("isWord") and t.get("lemmaId")]
    if not ids:
        return None
    states: dict[int, str] = {}
    uniq = sorted(set(ids))
    for i in range(0, len(uniq), 500):
        chunk = uniq[i:i + 500]
        for row in engine.db.query(
            f"SELECT lexeme_id, state FROM user_word WHERE lexeme_id IN ({','.join('?' * len(chunk))})",
            tuple(chunk),
        ):
            states[row["lexeme_id"]] = row["state"]
    known = sum(1 for i in ids if states.get(i) in ("known", "ignored"))
    unknown_lemmas = sum(1 for i in uniq if states.get(i, "unknown") == "unknown")
    from datetime import UTC, datetime

    return Comprehension(
        score=known / len(ids), knownTokens=known, totalTokens=len(ids),
        unknownLemmas=unknown_lemmas, computedAt=datetime.now(UTC).isoformat(),
    )


def update_comprehension(engine: Any, media_id: str) -> Comprehension | None:
    """Recompute and store comprehension."""
    c = compute_comprehension(engine, media_id)
    if c is not None:
        engine.prefs.set(f"comprehension:{media_id}", c.model_dump(mode="json", exclude_none=True))
    return c


def cached_comprehension(engine: Any, media_id: str) -> Comprehension | None:
    """Stored comprehension, if any."""
    raw = engine.prefs.get(f"comprehension:{media_id}")
    return Comprehension(**raw) if raw else None


# -- watch folders ------------------------------------------------------------------------------
class FolderWatcher:
    """Polls the folders in settings `user.library.watchFolders` and imports new files."""

    def __init__(self, engine: Any, interval: float = 60.0) -> None:
        self.engine = engine
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def folders(self) -> list[Path]:
        try:
            user = self.engine.settings.get().user or {}
        except Exception:  # noqa: BLE001
            return []
        lib = user.get("library", {}) if isinstance(user, dict) else {}
        return [Path(p).expanduser() for p in lib.get("watchFolders", []) if p]

    def scan_once(self) -> int:
        n = 0
        for folder in self.folders():
            if folder.is_dir():
                try:
                    n += len(import_path(self.engine, folder))
                except OSError as e:
                    log.warning("watch folder %s: %s", folder, e)
        return n

    def start(self) -> None:
        if self._thread:
            return

        def loop() -> None:
            while not self._stop.wait(self.interval):
                self.scan_once()

        self._thread = threading.Thread(target=loop, name="folder-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
