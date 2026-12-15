"""Translate ahead: get videos ready to watch later (subtitles made if missing, then translated)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

ACTIVE = ("queued", "running", "waiting_network")
KINDS = ("prepare", "translate", "transcribe")


def _by_line(origin: str | None) -> bool:
    from app.subtitles.translate import BY_LINE

    return bool(origin and origin.startswith(BY_LINE))


def states(engine: Any, tgt: str, media_ids: list[str] | None = None, *, jobs: bool = True) -> dict[str, str]:
    """Per media: "translated" (line by line, or a human track in `tgt`), "older" (an older machine
    translation), "subtitles" (subtitles to translate), "none" (no subtitles yet) or "busy" (queued)."""
    rows = engine.db.query("SELECT id FROM media") if media_ids is None else [{"id": m} for m in media_ids]
    out = {str(r["id"]): "none" for r in rows}
    from app.ai import translators

    better = translators.choose(engine) is not None  # "older" only when redoing it would use context
    for t in engine.db.query(
            "SELECT t.media_id, t.lang, t.kind, t.origin, (SELECT COUNT(*) FROM subtitle_line l WHERE l.track_id=t.id) n "
            "FROM subtitle_track t"):
        mid = str(t["media_id"])
        if mid not in out or not t["n"]:
            continue
        rank = {"none": 0, "subtitles": 1, "older": 2, "translated": 3}
        if t["lang"] == tgt:
            s = "translated" if t["kind"] != "mt" or _by_line(t["origin"]) or not better else "older"
        elif t["lang"] != "und" and t["kind"] != "mt":
            s = "subtitles"
        else:
            continue
        if rank[s] > rank[out[mid]]:
            out[mid] = s
    for j in [] if not jobs else engine.db.query(f"SELECT media_id FROM job WHERE status IN ({','.join('?' * len(ACTIVE))}) "
                             f"AND kind IN ({','.join('?' * len(KINDS))})", (*ACTIVE, *KINDS)):
        if j["media_id"] in out:
            out[str(j["media_id"])] = "busy"
    return out


def media_for(engine: Any, paths: list[str], media_ids: list[str]) -> list[str]:
    """Media ids for library paths (a folder means every video in it, subfolders included) and ids."""
    from app.media import folders

    ids = list(media_ids)
    for rel in paths:
        p = folders.resolve(rel)
        if p.is_dir():
            ids += [str(r["id"]) for r in folders._under(engine, str(p), "id")]
        else:
            ids += [str(r["id"]) for r in engine.db.query("SELECT id FROM media WHERE local_path=?", (str(p),))]
    return list(dict.fromkeys(ids))


def queue(engine: Any, media_ids: list[str], tgt: str, *, transcribe: bool, redo: bool) -> dict[str, Any]:
    """Queue one `prepare` job per video that needs work; say what was skipped and why."""
    st = states(engine, tgt, media_ids)
    jobs: list[str] = []
    skipped = {"ready": 0, "busy": 0, "noSubtitles": 0}
    for mid in media_ids:
        s = st.get(mid, "none")
        if s == "translated" or (s == "older" and not redo):
            skipped["ready"] += 1
        elif s == "busy":
            skipped["busy"] += 1
        elif s == "none" and not (transcribe and _has_file(engine, mid)):
            skipped["noSubtitles"] += 1
        else:
            jobs.append(str(engine.jobs.enqueue(
                "prepare", {"mediaId": mid, "tgt": tgt, "transcribe": transcribe, "force": s == "older"},
                media_id=mid).id))
    return {"jobIds": jobs, "skipped": skipped}


def _has_file(engine: Any, media_id: str) -> bool:
    row = engine.db.query_one("SELECT local_path FROM media WHERE id=?", (media_id,))
    return bool(row and row["local_path"] and Path(row["local_path"]).is_file())


class _Part:
    """A job context reporting progress into [lo, hi] of the whole job."""

    def __init__(self, ctx: Any, lo: float, hi: float) -> None:
        self.ctx, self.lo, self.hi, self.engine = ctx, lo, hi, ctx.engine

    def progress(self, f: float, m: str | None = None) -> None:
        self.ctx.progress(self.lo + (self.hi - self.lo) * f, m)

    def check_cancelled(self) -> None:
        self.ctx.check_cancelled()


def prepare(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    """Subtitles (Whisper) when the video has none and that was asked for, then the translation."""
    from app.jobs.kinds import transcribe as transcribe_job
    from app.subtitles.translate import translate_media

    engine, mid, tgt = ctx.engine, payload["mediaId"], payload["tgt"]
    out: dict[str, Any] = {}
    if states(engine, tgt, [mid], jobs=False)[mid] == "none":
        if not payload.get("transcribe"):
            return {"skipped": "no subtitles"}
        out["transcribed"] = transcribe_job.handler({"mediaId": mid}, _Part(ctx, 0.0, 0.5))
        lo = 0.5
    else:
        lo = 0.0
    part = _Part(ctx, lo, 1.0)
    part.progress(0.0, "Translating")

    def report(f: float, m: str) -> None:
        part.check_cancelled()
        part.progress(f, m)
    out.update(translate_media(engine, mid, tgt, force=bool(payload.get("force")), progress=report))
    return out
