""""Generate subtitles" job (4A): Whisper on a media file → timed `whisper` track (offline)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

KIND = "transcribe"


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.ai import runtime
    from app.ai.backends.asr import segments_to_json3
    from app.media.audio import extract_wav
    from app.media.library import media_dirs
    from app.subtitles.sessions import ingest_and_store, refresh_sessions

    engine = ctx.engine
    media_id = payload["mediaId"]
    row = engine.db.query_one("SELECT local_path, lang FROM media WHERE id=?", (media_id,))
    if row is None or not row["local_path"]:
        raise RuntimeError("this media has no local file to transcribe")
    # the language picked for this media; otherwise let Whisper detect it (never guess from the
    # user's study languages: a wrong forced language makes Whisper drop most of the lines)
    lang = payload.get("lang") or row["lang"]
    ctx.progress(0.02, "Extracting audio")
    _, cache = media_dirs(engine)
    wav = extract_wav(Path(row["local_path"]), cache / f"{media_id}.16k.wav")
    ctx.progress(0.1, "Transcribing (Whisper)")
    result = runtime.transcribe(str(wav), lang)
    ctx.check_cancelled()
    ctx.progress(0.9, "Processing subtitles")
    if not lang and result.get("language") in ("ja", "ko", "zh", "vi", "de", "ru", "en"):
        engine.db.execute("UPDATE media SET lang=? WHERE id=? AND lang IS NULL", (result["language"], media_id))
    body = json.dumps(segments_to_json3(result["segments"]), ensure_ascii=False)
    track = ingest_and_store(
        engine, media_id,
        {"format": "json3", "lang": lang or result.get("language"), "kind": "whisper", "body": body,
         "label": "Whisper (machine)"},
        f"{media_id}-whisper",
    )
    refresh_sessions(engine, media_id)
    from app.media.library import update_comprehension

    update_comprehension(engine, media_id)
    return {"trackId": track.id, "cues": len(track.cues or []), "language": result.get("language")}
