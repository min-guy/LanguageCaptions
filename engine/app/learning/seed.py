"""7B: seed known words for a new language — mark the N most frequent words known, with N chosen directly
or estimated by a short placement quiz (words sampled from frequency bands)."""

from __future__ import annotations

import random
from typing import Any

BANDS = [100, 250, 500, 1000, 2000, 3000, 5000, 8000, 12000, 20000]


def frequent_headwords(ctx: Any, lang: str, limit: int) -> list[str]:
    """Most frequent dictionary headwords of a language."""
    from app.dictionary.resolve import get_dictionary

    svc = get_dictionary(ctx)
    if not svc.available:
        return []
    rows = svc._conn().execute(
        "SELECT headword, MIN(freq_rank) AS r FROM dict_entry WHERE lang=? AND freq_rank IS NOT NULL "
        "AND (pos IS NULL OR pos NOT IN ('punct','symbol','num')) GROUP BY headword ORDER BY r LIMIT ?",
        (lang, limit),
    ).fetchall()
    return [str(r[0]) for r in rows]


def lemma_ids_for(ctx: Any, lang: str, words: list[str]) -> list[int]:
    """Tokenize each headword like subtitles are tokenized, so seeded states hit the same lexemes."""
    from app.dictionary.resolve import pack_for, tokenize_text
    from app.learning import vocab

    pack = pack_for(lang)
    ids: list[int] = []
    for w in words:
        for t in tokenize_text(lang, w, None):
            if t.isWord and t.lemma:
                ids.append(vocab.upsert_lexeme(ctx.db, lang, *vocab.token_key(t, pack.reading(t))))
    return list(dict.fromkeys(ids))


def seed_top(ctx: Any, lang: str, n: int) -> int:
    """Mark the n most frequent words known; returns how many lexemes changed."""
    from app.learning import vocab

    ids = lemma_ids_for(ctx, lang, frequent_headwords(ctx, lang, max(0, min(n, 30000))))
    changed = vocab.set_states(ctx, dict.fromkeys(ids, "known"), only_from=("unknown",))
    return len(changed)


def quiz(ctx: Any, lang: str, per_band: int = 4, seed: int | None = None) -> list[dict[str, Any]]:
    """Placement quiz: a few words from each frequency band."""
    words = frequent_headwords(ctx, lang, BANDS[-1])
    rng = random.Random(seed)
    out: list[dict[str, Any]] = []
    lo = 0
    for hi in BANDS:
        band = words[lo:hi]
        lo = hi
        for w in rng.sample(band, min(per_band, len(band))):
            out.append({"word": w, "band": hi})
    return out


def estimate(answers: list[dict[str, Any]]) -> int:
    """Largest band where the learner knows ≥ 75% of the sampled words (bands must be passed in order)."""
    known = 0
    for hi in BANDS:
        a = [x for x in answers if x.get("band") == hi]
        if not a:
            continue
        if sum(1 for x in a if x.get("known")) / len(a) >= 0.75:
            known = hi
        else:
            break
    return known
