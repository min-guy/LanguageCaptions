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
    from app.ai import translators
    from app.media.identity import group

    rows = engine.db.query("SELECT id FROM media") if media_ids is None else [{"id": m} for m in media_ids]
    better = translators.choose(engine) is not None  # "older" only when redoing it would use context
    rank = {"none": 0, "subtitles": 1, "older": 2, "translated": 3}
    own: dict[str, str] = {}  # each media's own tracks
    for t in engine.db.query(
            "SELECT t.media_id, t.lang, t.kind, t.origin, (SELECT COUNT(*) FROM subtitle_line l WHERE l.track_id=t.id) n "
            "FROM subtitle_track t"):
        if not t["n"]:
            continue
        if t["lang"] == tgt:
            s = "translated" if t["kind"] != "mt" or _by_line(t["origin"]) or not better else "older"
        elif t["lang"] != "und" and t["kind"] != "mt":
            s = "subtitles"
        else:
            continue
        mid = str(t["media_id"])
        if rank[s] > rank[own.get(mid, "none")]:
            own[mid] = s
    out: dict[str, str] = {}
    for r in rows:  # a download counts the subtitles of the page it came from (its identity group)
        mid = str(r["id"])
        ids = [mid, *group(engine, mid)] if own.keys() else [mid]
        out[mid] = max((own.get(i, "none") for i in ids), key=lambda x: rank[x])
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
    skipped = {"ready": 0, "busy": 0, "noSubtitles": 0, "otherLanguage": 0}
    for mid in media_ids:
        s = st.get(mid, "none")
        if s == "translated" or (s == "older" and not redo):
            skipped["ready"] += 1
        elif s == "busy":
            skipped["busy"] += 1
        elif s == "none" and not (transcribe and _has_file(engine, mid)):
            skipped["noSubtitles"] += 1
        elif s == "none" and _other_language(engine, mid):
            skipped["otherLanguage"] += 1
        else:
            jobs.append(str(engine.jobs.enqueue(
                "prepare", {"mediaId": mid, "tgt": tgt, "transcribe": transcribe, "force": s == "older"},
                media_id=mid).id))
    return {"jobIds": jobs, "skipped": skipped}


class OtherLanguage(RuntimeError):
    """The video's speech is not in a language the user is learning."""


def _other_language(engine: Any, media_id: str, lang: str | None = None) -> str | None:
    """The video's (detected) language when it is not one the user is learning, else None."""
    from app.subtitles.sessions import target_langs

    if lang is None:
        row = engine.db.query_one("SELECT lang FROM media WHERE id=?", (media_id,))
        lang = row["lang"] if row else None
    learning = target_langs(engine)
    return lang if lang and learning and lang not in learning else None


def _lang_name(code: str) -> str:
    return {"zh": "Chinese", "ja": "Japanese", "ko": "Korean", "vi": "Vietnamese", "de": "German", "ru": "Russian",
            "en": "English"}.get(code, code)


def _has_file(engine: Any, media_id: str) -> bool:
    row = engine.db.query_one("SELECT local_path FROM media WHERE id=?", (media_id,))
    return bool(row and row["local_path"] and Path(row["local_path"]).is_file())


def _other_message(lang: str) -> str:
    return (f"The audio is {_lang_name(lang)}, not a language you're learning, so no subtitles were made. "
            "Add a subtitle file in your language next to the video (same name, e.g. .ko.srt), or watch it on the "
            "site it came from first so its subtitles are saved")


class _Part:
    """A job context reporting progress into [lo, hi] of the whole job."""

    def __init__(self, ctx: Any, lo: float, hi: float) -> None:
        self.ctx, self.lo, self.hi, self.engine = ctx, lo, hi, ctx.engine

    def progress(self, f: float, m: str | None = None) -> None:
        self.ctx.progress(self.lo + (self.hi - self.lo) * f, m)

    def check_cancelled(self) -> None:
        self.ctx.check_cancelled()


def prepare(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    """Subtitles (Whisper) when the video has none and that was asked for, then the translation. Nobody is
    waiting, so the strongest installed models that fit the GPU are used (runtime.best_quality)."""
    from app.ai import runtime

    with runtime.best_quality():
        return _prepare(payload, ctx)


def _prepare(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.jobs.kinds import transcribe as transcribe_job
    from app.subtitles.translate import translate_media

    engine, mid, tgt = ctx.engine, payload["mediaId"], payload["tgt"]
    out: dict[str, Any] = {}
    if states(engine, tgt, [mid], jobs=False)[mid] == "none":
        if not payload.get("transcribe"):
            return {"skipped": "no subtitles"}
        if other := _other_language(engine, mid):
            raise OtherLanguage(_other_message(other))
        out["transcribed"] = transcribe_job.handler({"mediaId": mid}, _Part(ctx, 0.0, 0.5))
        heard = out["transcribed"].get("language")
        if other := _other_language(engine, mid, heard):
            # don't keep (or translate) subtitles of speech the user isn't learning
            tid = out["transcribed"]["trackId"]
            engine.db.execute("DELETE FROM subtitle_line WHERE track_id=?", (tid,))
            engine.db.execute("DELETE FROM subtitle_track WHERE id=?", (tid,))
            raise OtherLanguage(_other_message(other))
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
