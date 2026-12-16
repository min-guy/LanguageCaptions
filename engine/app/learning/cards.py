"""Card creation (mining): ffmpeg clip + frame for local media, or base64 uploads (extension)."""

from __future__ import annotations

import base64
import binascii
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from app.api.common import ApiError, EngineContext
from app.contracts import Card, CreateCardRequest, MediaRef, Token
from app.contracts.generated.Card import GrammarItem
from app.learning import grammar
from app.media import clips

log = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 20 * 1024 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024
_AUDIO_EXT = {"audio/ogg": ".ogg", "audio/opus": ".opus", "audio/webm": ".webm", "audio/mpeg": ".mp3",
              "audio/mp4": ".m4a", "audio/wav": ".wav", "audio/x-wav": ".wav"}
_IMAGE_EXT = {"image/webp": ".webp", "image/png": ".png", "image/jpeg": ".jpg"}


def media_dir(ctx: EngineContext) -> Path:
    """Folder for card media (settings override or data dir)."""
    d = ctx.settings.get().device
    raw = d.mediaDir if d and d.mediaDir else None
    return Path(raw) if raw else ctx.config.data_dir / "media"


def cards_dir(ctx: EngineContext) -> Path:
    """Folder where card audio/images are saved."""
    d = media_dir(ctx) / "cards"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _decode(data: str, mime: str | None, table: dict[str, str], limit: int, what: str) -> tuple[bytes, str]:
    base = (mime or "").split(";")[0].strip().lower()
    if base not in table:
        raise ApiError(422, "bad_mime", f"unsupported {what} mime type: {mime!r}")
    if len(data) > limit * 4 // 3 + 8:
        raise ApiError(413, "payload_too_large", f"{what} too large")
    try:
        raw = base64.b64decode(data.split(",", 1)[-1], validate=False)
    except (binascii.Error, ValueError) as e:
        raise ApiError(422, "bad_base64", f"invalid base64 {what}") from e
    if not raw or len(raw) > limit:
        raise ApiError(422, "bad_payload", f"{what} empty or too large")
    return raw, table[base]


def _media_ref(row: dict[str, Any] | None, fallback: MediaRef) -> MediaRef:
    if not row:
        return fallback
    return MediaRef(
        mediaId=row["id"], source=row["source"], site=row["site"], title=row["title"],
        episode=row["episode"], url=row["source_ref"], durationMs=row["duration_ms"],
    )


def card_from_row(ctx: EngineContext, row: Any) -> Card:
    """Card model from a database row."""
    media = ctx.media.get(row["media_id"]) if row["media_id"] else None
    ref = _media_ref(media, MediaRef(mediaId=row["media_id"] or "", source="generic"))
    cid = row["id"]
    lex = ctx.db.query_one("SELECT lemma, reading, lang FROM lexeme WHERE id=?", (row["lexeme_id"],)) \
        if row["lexeme_id"] is not None else None
    lang = (lex["lang"] if lex else None) or (media.get("lang") if media else None)
    return Card(
        lang=lang, tokens=card_tokens(ctx, lang, row["sentence"]) if lang else None,
        gloss=card_gloss(ctx, lang, lex["lemma"], lex["reading"] or None) if lex and lang else None,
        grammar=[GrammarItem(**grammar.brief(p)) for p in grammar.find(lang, row["sentence"])] or None,
        id=cid, template=row["template"], lemmaId=row["lexeme_id"], sentence=row["sentence"],
        translation=row["translation"],
        audioPath=f"/api/v1/cards/{cid}/audio" if row["audio_path"] else None,
        imagePath=f"/api/v1/cards/{cid}/image" if row["image_path"] else None,
        media=ref, startMs=row["start_ms"] or 0, endMs=row["end_ms"] or 0,
        lemma=lex["lemma"] if lex else None, reading=(lex["reading"] or None) if lex else None,
    )


def get_card_row(ctx: EngineContext, card_id: str) -> Any:
    """Raw card row (404 if missing)."""
    row = ctx.db.query_one("SELECT * FROM card WHERE id=?", (card_id,))
    if row is None:
        raise ApiError(404, "not_found", f"card {card_id} not found")
    return row


def get_card(ctx: EngineContext, card_id: str) -> Card:
    """One card by id."""
    return card_from_row(ctx, get_card_row(ctx, card_id))


def create_card(ctx: EngineContext, req: CreateCardRequest) -> Card:
    """Create a card (saves its audio/image, links the word, schedules review)."""
    if req.endMs < req.startMs:
        raise ApiError(422, "bad_range", "endMs must be >= startMs")
    card_id = uuid.uuid4().hex
    out = cards_dir(ctx)
    audio: Path | None = None
    image: Path | None = None
    media_row = ctx.media.get(req.media.mediaId)
    if media_row is None:
        ctx.media.upsert(req.media)
        media_row = ctx.media.get(req.media.mediaId)
    from app.media.identity import local_file

    local = local_file(ctx, req.media.mediaId)  # own file, or a download linked to this streamed video

    if req.audioBase64:
        raw, ext = _decode(req.audioBase64, req.audioMime, _AUDIO_EXT, MAX_AUDIO_BYTES, "audio")
        audio = out / f"{card_id}{ext}"
        audio.write_bytes(raw)
    if req.imageBase64:
        raw, ext = _decode(req.imageBase64, req.imageMime, _IMAGE_EXT, MAX_IMAGE_BYTES, "image")
        image = out / f"{card_id}{ext}"
        image.write_bytes(raw)

    # Local media: cut with ffmpeg whatever was not uploaded (audio and frame run in parallel).
    if local is not None and (audio is None or image is None):
        mid = (req.startMs + req.endMs) // 2
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                fa = (pool.submit(clips.cut_audio, local, req.startMs, req.endMs, out / f"{card_id}.opus")
                      if audio is None else None)
                fi = (pool.submit(clips.extract_frame, local, mid, out / f"{card_id}.webp")
                      if image is None else None)
                audio = fa.result() if fa else audio
                image = fi.result() if fi else image
        except clips.ClipError as e:
            # Card is still useful without media (e.g. audio-only file has no frame).
            for p in (out / f"{card_id}.opus", out / f"{card_id}.webp"):
                if p.exists() and p not in (audio, image):
                    p.unlink()
            if audio is None and image is None:
                raise ApiError(422, "clip_failed", str(e)) from e

    lexeme_id = req.lemmaId
    if lexeme_id is not None and ctx.db.query_one("SELECT 1 FROM lexeme WHERE id=?", (lexeme_id,)) is None:
        raise ApiError(422, "unknown_lemma", f"lemmaId {lexeme_id} not found")
    ctx.db.execute(
        "INSERT INTO card(id, lexeme_id, template, sentence, translation, notes, audio_path, image_path,"
        " media_id, start_ms, end_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (card_id, lexeme_id, req.template, req.sentence, req.translation, req.notes,
         str(audio) if audio else None, str(image) if image else None, req.media.mediaId,
         req.startMs, req.endMs),
    )
    if lexeme_id is not None:
        mark_learning(ctx, lexeme_id)
    try:  # a merged multi-line translation is replaced by the line's own (in the background)
        from app.learning.card_translation import queue_if_merged

        queue_if_merged(ctx, card_id)
    except Exception:
        log.debug("card translation check failed", exc_info=True)
    return get_card(ctx, card_id)



def card_gloss(ctx: EngineContext, lang: str, lemma: str, reading: str | None) -> str | None:
    """The word's first dictionary meanings in the help language (None when the dictionary has none)."""
    from app.dictionary.resolve import effective_help_lang, get_dictionary

    try:
        hit = get_dictionary(ctx).lookup(lang, lemma, effective_help_lang(ctx, None), reading=reading)
    except Exception:
        log.debug("no gloss for %s", lemma, exc_info=True)
        return None
    senses = [s.gloss for e in hit.entries[:1] for s in e.senses if s.gloss][:2]
    return "; ".join(senses) or None


def card_tokens(ctx: EngineContext, lang: str, sentence: str) -> list[Token] | None:
    """The sentence's tokens with readings, lemma ids and word states of words already in the vocabulary
    (read only: nothing is added). None when the sentence can't be tokenized."""
    from app.dictionary.resolve import tokenize_text
    from app.learning import vocab

    try:
        tokens = tokenize_text(lang, sentence, vocab.list_overrides(ctx.db, lang))
    except Exception:
        log.debug("card sentence not tokenized", exc_info=True)
        return None
    out: list[Token] = []
    for t in tokens:
        if not t.isWord:
            out.append(t)
            continue
        r = ctx.db.query_one("SELECT l.id, COALESCE(w.state, 'unknown') AS state FROM lexeme l LEFT JOIN user_word w "
                             "ON w.lexeme_id=l.id WHERE l.lang=? AND l.lemma=? ORDER BY l.reading=? DESC LIMIT 1",
                             (lang, t.lemma, t.reading or ""))
        out.append(t.model_copy(update={"lemmaId": r["id"] if r else None, "state": r["state"] if r else "unknown"}))
    return out


def mark_learning(ctx: EngineContext, lexeme_id: int) -> bool:
    """Mining moves a word to `learning` (never demotes known/ignored words)."""
    from app.learning import vocab

    return vocab.promote_mined(ctx, lexeme_id)
