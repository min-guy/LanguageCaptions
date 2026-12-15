"""Cards whose translation is a whole merged sentence. Older machine translations were made for several subtitle
lines together and split over them, and mining a short line then saved the merged sentence ("그럴 리가요" →
"Maybe I've already done the first few, and I'm just wondering what to call it."). Such a card's line is
translated again on its own (with the next lines as background) and its translation replaced."""

from __future__ import annotations

import logging
import re
from typing import Any

log = logging.getLogger(__name__)
KIND = "card_translation"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def merged_source(ctx: Any, media_id: str | None, start: int | None, end: int | None,
                  translation: str | None) -> dict[str, Any] | None:
    """The line's source track when `translation` is the merged translation of several lines (else None)."""
    from app.contracts import Cue
    from app.subtitles.sessions import help_lang_for
    from app.subtitles.translate import BY_LINE, GROUPING_V2, join_texts, merge_sentences

    if not media_id or start is None or end is None or not translation:
        return None
    tgt = help_lang_for(ctx)
    for t in ctx.db.query("SELECT id, origin FROM subtitle_track WHERE media_id=? AND kind='mt' AND lang=?",
                          (media_id, tgt)):
        origin = str(t["origin"] or "")
        if origin.startswith(BY_LINE) or not str(t["id"]).endswith(f"-mt-{tgt}"):
            continue
        src_id = str(t["id"])[: -len(f"-mt-{tgt}")]
        src = ctx.db.query_one("SELECT lang FROM subtitle_track WHERE id=?", (src_id,))
        if not src:
            continue
        window = (start - 30_000, end + 30_000)
        rows = ctx.db.query("SELECT start_ms, end_ms, text FROM subtitle_line WHERE track_id=? AND end_ms>=? AND "
                            "start_ms<=? ORDER BY start_ms", (src_id, *window))
        cues = [Cue(id=str(i), startMs=r["start_ms"], endMs=r["end_ms"], text=r["text"]) for i, r in enumerate(rows)]
        k = next((i for i, c in enumerate(cues) if c.startMs == start and c.endMs == end), None)
        if k is None:
            continue
        parts = {(r["start_ms"], r["end_ms"]): str(r["text"]) for r in ctx.db.query(
            "SELECT start_ms, end_ms, text FROM subtitle_line WHERE track_id=? AND end_ms>=? AND start_ms<=?",
            (t["id"], *window))}
        for g in merge_sentences(cues, lang=str(src["lang"]) if origin == GROUPING_V2 else None):
            if k not in g:
                continue
            whole = join_texts([p for i in g if (p := parts.get((cues[i].startMs, cues[i].endMs)))], tgt)
            if len(g) > 1 and _norm(whole) == _norm(translation):
                return {"lang": str(src["lang"]), "tgt": tgt, "after": [c.text for c in cues[k + 1:k + 3]]}
    return None


def queue_if_merged(ctx: Any, card_id: str) -> str | None:
    """Queue a re-translation of the card's line when its translation is a merged sentence."""
    c = ctx.db.query_one("SELECT media_id, start_ms, end_ms, translation FROM card WHERE id=?", (card_id,))
    if not c or not merged_source(ctx, c["media_id"], c["start_ms"], c["end_ms"], c["translation"]):
        return None
    active = ctx.db.query_one("SELECT 1 FROM job WHERE kind=? AND status IN ('queued','running') AND "
                              "payload_json LIKE ?", (KIND, f'%"{card_id}"%'))
    return None if active else str(ctx.jobs.enqueue(KIND, {"cardId": card_id}).id)


def repair_all(ctx: Any) -> int:
    """Queue every card that holds a merged translation (run at engine start; cheap when none)."""
    n = 0
    for r in ctx.db.query("SELECT id FROM card WHERE media_id IS NOT NULL AND start_ms IS NOT NULL AND "
                          "translation IS NOT NULL"):
        try:
            n += queue_if_merged(ctx, str(r["id"])) is not None
        except Exception:
            log.debug("card translation check failed", exc_info=True)
    return n


def retranslate(ctx: Any, card_id: str) -> dict[str, Any]:
    """Translate the card's line on its own and store it as the card's translation."""
    from app.ai import runtime, translators

    c = ctx.db.query_one("SELECT sentence, media_id, start_ms, end_ms, translation FROM card WHERE id=?", (card_id,))
    if not c:
        return {"skipped": "card deleted"}
    src = merged_source(ctx, c["media_id"], c["start_ms"], c["end_ms"], c["translation"])
    if not src:
        return {"skipped": "translation already fits the line"}
    text = str(c["sentence"])
    out: str | None = None
    picked = translators.choose(ctx)
    if picked is not None:
        primary, fallback = picked[1]
        for fn in (primary, fallback):
            if fn is None:
                continue
            try:
                out = fn([text], src["lang"], src["tgt"], before=[], after=src["after"], title=None)[0]
                break
            except Exception:
                log.info("line translator failed for card %s", card_id, exc_info=True)
    if not out:
        out = runtime.translate([text], src["lang"], src["tgt"])[0]
    ctx.db.execute("UPDATE card SET translation=? WHERE id=?", (out.strip(), card_id))
    return {"cardId": card_id, "translation": out.strip()}
