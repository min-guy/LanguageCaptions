"""Training beyond flashcards: word frequency ranks, searching every subtitle line in the library, hearing a word
in the videos it was in, "almost understood" sentences (exactly one unknown word), dictation drills and saved
phrases. No AI models: everything comes from the stored subtitle lines, their tokens and the user's word states."""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.api.common import EngineContext

MAX_CLIP_MS = 30_000
SCAN_LIMIT = 300_000  # subtitle lines looked at for "almost understood" sentences
UNDERSTOOD = ("known", "ignored", "learning")  # a learning word was already started: it doesn't block a line
# Grammar bits, names and numbers are never "the new word" of a line (they don't block it either).
CONTENT_POS = {"noun", "verb", "adj", "adv"}
NOT_A_TARGET = {"part", "punct", "sym", "num", "propn", "suffix", "prefix", "x-punct"}


def _target_word(t: dict[str, Any]) -> bool:
    lemma = str(t.get("lemma") or "")
    return (str(t.get("pos") or "").lower() not in NOT_A_TARGET and not lemma.startswith(("'", "’"))
            and any(c.isalpha() for c in lemma))


# -- frequency ------------------------------------------------------------------------------------
def rank_lexemes(ctx: EngineContext, lang: str) -> None:
    """Give every lexeme of `lang` its rank in dict.db's frequency list (lexeme_freq; NULL when not listed).
    Only new lexemes are looked up, unless dict.db was rebuilt since."""
    from app.dictionary.resolve import get_dictionary

    dic = get_dictionary(ctx)
    if not dic.available:
        return
    stamp = dic.stamp()
    src = ctx.db.query_one("SELECT stamp FROM freq_source WHERE lang=?", (lang,))
    if not src or src["stamp"] != stamp:
        ctx.db.execute("DELETE FROM lexeme_freq WHERE lexeme_id IN (SELECT id FROM lexeme WHERE lang=?)", (lang,))
        ctx.db.execute("INSERT OR REPLACE INTO freq_source(lang, stamp) VALUES (?,?)", (lang, stamp))
    missing = ctx.db.query(
        "SELECT id, lemma FROM lexeme l WHERE lang=? AND NOT EXISTS "
        "(SELECT 1 FROM lexeme_freq f WHERE f.lexeme_id=l.id)", (lang,))
    if not missing:
        return
    key = f"freq:{lang}:{stamp}"
    table: dict[str, int] | None = ctx.extras.get(key)
    if table is None:
        table = {}
        for w, r in sorted(dic.freq_list(lang), key=lambda x: x[1]):
            table.setdefault(w, r)
            table.setdefault(w.lower(), r)
        ctx.extras[key] = table
    with ctx.db.transaction() as conn:
        conn.executemany("INSERT OR REPLACE INTO lexeme_freq(lexeme_id, rank) VALUES (?,?)",
                         [(r["id"], table.get(r["lemma"]) or table.get(r["lemma"].lower())) for r in missing])


# -- lines ------------------------------------------------------------------------------------------
from app.media.identity import LOCAL_SQL as LOCAL
from app.media.identity import local_file

_LINE = ("SELECT sl.id, sl.start_ms, sl.end_ms, sl.text, sl.translation, st.lang, st.media_id, st.id AS track_id, "
         "COALESCE(m.title, m.id) AS title, m.episode, " + LOCAL + " AS local_path "
         "FROM subtitle_line sl JOIN subtitle_track st ON st.id=sl.track_id JOIN media m ON m.id=st.media_id ")


def _has_file(path: str | None) -> bool:
    return bool(path) and Path(str(path)).is_file()


def clip_path(media_id: str, start_ms: int, end_ms: int) -> str:
    """Engine path of a line's audio cut from the local video (`GET /clips/{id}/audio`)."""
    return f"/api/v1/clips/{media_id}/audio?startMs={start_ms}&endMs={end_ms}"


def _translation(ctx: EngineContext, media_id: str, lang: str, start: int, end: int,
                 track_id: str | None = None) -> str | None:
    """The line of another track of the same video (the help language first, human before machine) playing at
    the same time. A machine translation is split over the cues of its sentence, so the whole sentence is
    given (rebuilt from the cues around the line)."""
    from app.subtitles.sessions import help_lang_for

    mid = (start + end) // 2
    row = ctx.db.query_one(
        "SELECT sl.text, st.kind, st.id AS tid, st.lang, st.origin FROM subtitle_line sl "
        "JOIN subtitle_track st ON st.id=sl.track_id WHERE st.media_id=? AND st.lang!=? AND sl.start_ms<=? "
        "AND sl.end_ms>=? ORDER BY st.lang=? DESC, st.kind='mt', st.kind='auto' LIMIT 1",
        (media_id, lang, mid, mid, help_lang_for(ctx)))
    if not row:
        return None
    if row["kind"] != "mt" or not track_id:
        return str(row["text"])
    from app.contracts import Cue
    from app.subtitles.align import align_translation
    from app.subtitles.translate import sentence_translations

    window = (start - 30_000, end + 30_000)

    def cues(tid: str) -> list[Cue]:
        return [Cue(id=str(r["id"]), startMs=r["start_ms"], endMs=r["end_ms"], text=r["text"])
                for r in ctx.db.query("SELECT id, start_ms, end_ms, text FROM subtitle_line WHERE track_id=? AND "
                                      "end_ms>=? AND start_ms<=? ORDER BY start_ms", (tid, *window))]

    src = cues(track_id)
    k = next((i for i, c in enumerate(src) if c.startMs == start and c.endMs == end), None)
    if k is None:
        return str(row["text"])
    aligned = align_translation(src, cues(row["tid"]))
    whole = sentence_translations(src, [a.translation for a in aligned], row["lang"], src_lang=lang,
                                 origin=row["origin"])
    return whole[k] or str(row["text"])


def _hit(ctx: EngineContext, r: Any) -> dict[str, Any]:
    audio = _has_file(r["local_path"])
    return {
        "lineId": r["id"], "mediaId": r["media_id"], "mediaTitle": r["title"], "episode": r["episode"],
        "lang": r["lang"], "text": r["text"], "startMs": r["start_ms"], "endMs": r["end_ms"],
        "translation": r["translation"] or _translation(ctx, r["media_id"], r["lang"], r["start_ms"], r["end_ms"],
                                                       r["track_id"]),
        "audioPath": clip_path(r["media_id"], r["start_ms"], r["end_ms"]) if audio else None,
    }


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def search_lines(ctx: EngineContext, q: str, lang: str | None = None, limit: int = 50,
                 offset: int = 0) -> dict[str, Any]:
    """Every subtitle line in the library containing `q` (case-insensitive for Latin/Cyrillic text)."""
    q = " ".join(q.split())
    if not q:
        return {"items": [], "total": 0}
    where, args = ["sl.text LIKE ? ESCAPE '\\'"], [_like(q)]
    if lang:
        where.append("st.lang=?")
        args.append(lang)
    cond = " AND ".join(where)
    total = ctx.db.query_one(
        "SELECT COUNT(*) AS n FROM subtitle_line sl JOIN subtitle_track st ON st.id=sl.track_id WHERE " + cond,
        tuple(args))
    rows = ctx.db.query(_LINE + "WHERE " + cond + " ORDER BY " + LOCAL + " IS NULL, title, m.episode, sl.start_ms "
                        "LIMIT ? OFFSET ?", (*args, max(1, min(limit, 200)), max(offset, 0)))
    seen: set[tuple[str, str]] = set()
    items = []
    for r in rows:  # a video with two tracks of the same language (site + auto captions) has the line twice
        k = (r["media_id"], " ".join(r["text"].split()))
        if k not in seen:
            seen.add(k)
            items.append(_hit(ctx, r))
    return {"items": items, "total": int(total["n"]) if total else 0}


def _token_like(lemma_id: int) -> str:
    return f'%"lemmaId": {int(lemma_id)},%'


def lines_with_word(ctx: EngineContext, lemma_id: int, limit: int = 20) -> dict[str, Any]:
    """Lines where the word occurs (any form of it), the ones whose audio can be played first."""
    lex = ctx.db.query_one("SELECT lang FROM lexeme WHERE id=?", (lemma_id,))
    if lex is None:
        return {"items": [], "total": 0}
    rows = ctx.db.query(_LINE + "WHERE st.lang=? AND sl.tokens_json LIKE ? "
                        "ORDER BY " + LOCAL + " IS NULL, LENGTH(sl.text), sl.id LIMIT ?",
                        (lex["lang"], _token_like(lemma_id), 500))
    seen: set[str] = set()
    items = []
    for r in rows:
        if r["text"] in seen:
            continue
        seen.add(r["text"])
        items.append(r)
    items.sort(key=lambda r: not _has_file(r["local_path"]))  # an existing file, not just a recorded path
    return {"items": [_hit(ctx, r) for r in items[:max(1, min(limit, 100))]], "total": len(items)}


def _tokens(raw: str | None) -> list[dict[str, Any]]:
    data = json.loads(raw or "{}")
    toks = data.get("tokens", []) if isinstance(data, dict) else data
    return [t for t in toks if isinstance(t, dict)]


def _states(ctx: EngineContext, lang: str) -> dict[int, str]:
    return {int(r["lexeme_id"]): r["state"] for r in ctx.db.query(
        "SELECT u.lexeme_id, u.state FROM user_word u JOIN lexeme l ON l.id=u.lexeme_id WHERE l.lang=?", (lang,))}


def almost_understood(ctx: EngineContext, lang: str, limit: int = 50) -> dict[str, Any]:
    """Sentences with exactly one unknown word (every other word known, learning or ignored): the easiest new
    words to learn, each with its best example line. Most frequent words first."""
    rank_lexemes(ctx, lang)
    states = _states(ctx, lang)
    best: dict[int, tuple[tuple[Any, ...], Any, dict[str, Any]]] = {}
    count: dict[int, int] = {}
    seen_text: set[str] = set()
    rows = ctx.db.query(_LINE.replace("SELECT ", "SELECT sl.tokens_json, ", 1)
                        + "WHERE st.lang=? AND sl.tokens_json IS NOT NULL LIMIT ?", (lang, SCAN_LIMIT))
    for r in rows:
        if r["text"] in seen_text:
            continue
        seen_text.add(r["text"])
        words = [t for t in _tokens(r["tokens_json"]) if t.get("isWord") and t.get("lemmaId") and _target_word(t)]
        if len(words) < 3 or len(words) > 25:
            continue
        unknown = {int(t["lemmaId"]) for t in words if states.get(int(t["lemmaId"]), "unknown") not in UNDERSTOOD}
        if len(unknown) != 1:
            continue
        lid = unknown.pop()
        count[lid] = count.get(lid, 0) + 1
        tok = next(t for t in words if int(t["lemmaId"]) == lid)
        score = (not _has_file(r["local_path"]), abs(len(words) - 8))  # playable, then not too short or long
        if lid not in best or score < best[lid][0]:
            best[lid] = (score, r, tok)
    if not best:
        return {"items": [], "total": 0}
    ids = list(best)
    info: dict[int, Any] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for r in ctx.db.query(
                "SELECT l.id, l.lemma, l.reading, f.rank FROM lexeme l LEFT JOIN lexeme_freq f ON f.lexeme_id=l.id "
                f"WHERE l.id IN ({','.join('?' * len(chunk))})", tuple(chunk)):
            info[int(r["id"])] = r
    order = sorted(ids, key=lambda i: (info[i]["rank"] is None if i in info else True,
                                       (info[i]["rank"] or 0) if i in info else 0, -count[i]))
    items = []
    for lid in order[:max(1, min(limit, 200))]:
        _, r, tok = best[lid]
        lx = info.get(lid)
        items.append({**_hit(ctx, r), "word": {
            "lemmaId": lid, "lemma": lx["lemma"] if lx else tok.get("lemma"),
            "reading": (lx["reading"] if lx else None) or tok.get("reading"), "freqRank": lx["rank"] if lx else None,
            "occurrences": count[lid], "start": tok.get("start"), "end": tok.get("end"),
        }})
    return {"items": items, "total": len(best)}


CONTENT_SHARE = 0.7  # how often the gap is a noun/verb/adjective/adverb; the rest of the time any word


def _gap(words: list[dict[str, Any]], text: str, states: dict[int, str],
         ranks: dict[int, int]) -> dict[str, Any] | None:
    """The word to blank out for a listening gap-fill. Every word can be chosen (particles, endings and names
    too); a word being learned comes first (that is what the drill is for), otherwise most gaps are content
    words, rarest known first, and the rest any word of the line. Blanks are chosen, not every n-th word, and
    the rest of the line stays as context."""
    cands = [t for t in words if any(c.isalpha() for c in str(t.get("surface") or ""))
             and isinstance(t.get("start"), int) and isinstance(t.get("end"), int)
             and text[t["start"]:t["end"]] == t.get("surface")]
    if not cands:
        return None
    order = {"learning": 0, "known": 1}

    def key(t: dict[str, Any]) -> tuple[int, int, float]:
        lid = int(t.get("lemmaId") or 0)
        return order.get(states.get(lid, "unknown"), 2), -ranks.get(lid, 0), random.random()

    learning = [t for t in cands if states.get(int(t.get("lemmaId") or 0)) == "learning"]
    content = [t for t in cands if str(t.get("pos") or "").lower() in CONTENT_POS]
    if learning:
        t = min(learning, key=lambda t: (str(t.get("pos") or "").lower() not in CONTENT_POS, random.random()))
    elif content and random.random() < CONTENT_SHARE:
        t = min(content, key=key)
    else:
        t = random.choice(cands)
    return {"start": t["start"], "end": t["end"], "answer": t["surface"], "lemma": t.get("lemma") or t["surface"],
            "lemmaId": int(t.get("lemmaId") or 0) or None, "pos": str(t.get("pos") or "").lower()}


def _options(gap: dict[str, Any], pool: dict[str, list[str]], n: int = 4) -> list[str]:
    """Multiple choice (as Clozemaster): the answer and words of the same kind heard in other lines."""
    same = [w for w in pool.get(gap.get("pos") or "", []) if w != gap["answer"]]
    other = [w for ws in pool.values() for w in ws if w != gap["answer"]]
    picks: list[str] = []
    for src in (same, other):
        random.shuffle(src)
        for w in src:
            if len(picks) >= n - 1:
                break
            if w not in picks:
                picks.append(w)
    out = [gap["answer"], *picks]
    random.shuffle(out)
    return out


def _card_gap(sentence: str, lemma: str | None, lemma_id: int | None) -> dict[str, Any] | None:
    i = sentence.find(lemma) if lemma else -1
    if i < 0 or not lemma:
        return None
    return {"start": i, "end": i + len(lemma), "answer": lemma, "lemma": lemma, "lemmaId": lemma_id}


def _tiles(text: str, words: list[dict[str, Any]]) -> list[str]:
    """Word-bank tiles: the line's written words where the language spaces them (Korean 리가요 stays one tile,
    not 리/가/요), else its tokens (Japanese, Chinese)."""
    if " " in text.strip():
        return [w for w in text.split() if any(c.isalnum() for c in w)]
    return [str(t["surface"]) for t in words if any(c.isalnum() for c in str(t.get("surface") or ""))]


def dictation(ctx: EngineContext, lang: str, limit: int = 10) -> dict[str, Any]:
    """Lines to write down from their audio: saved cards that have audio, then lines of local videos (lines with
    words being learned first). Each line is 2–15 words and 0.8–10 s long."""
    cards: list[dict[str, Any]] = []
    for c in ctx.db.query(
            "SELECT c.id, c.sentence, c.translation, c.audio_path, c.media_id, c.start_ms, c.end_ms, c.lexeme_id, "
            "l.lemma, "
            "COALESCE(m.title, '') AS title FROM card c LEFT JOIN lexeme l ON l.id=c.lexeme_id "
            "LEFT JOIN media m ON m.id=c.media_id WHERE c.audio_path IS NOT NULL AND COALESCE(l.lang, m.lang)=? "
            "ORDER BY random() LIMIT ?", (lang, limit)):
        if _has_file(c["audio_path"]):
            cards.append({"id": f"card-{c['id']}", "text": c["sentence"], "translation": c["translation"],
                          "audioPath": f"/api/v1/cards/{c['id']}/audio", "mediaId": c["media_id"],
                          "mediaTitle": c["title"], "startMs": c["start_ms"] or 0, "endMs": c["end_ms"] or 0,
                          "gap": _card_gap(c["sentence"] or "", c["lemma"], c["lexeme_id"])})
    rank_lexemes(ctx, lang)
    states = _states(ctx, lang)
    ranks = {int(r["lexeme_id"]): int(r["rank"]) for r in ctx.db.query(
        "SELECT f.lexeme_id, f.rank FROM lexeme_freq f JOIN lexeme l ON l.id=f.lexeme_id "
        "WHERE l.lang=? AND f.rank IS NOT NULL", (lang,))}
    rows = ctx.db.query(_LINE.replace("SELECT ", "SELECT sl.tokens_json, ", 1)
                        + "WHERE st.lang=? AND " + LOCAL + " IS NOT NULL AND sl.end_ms - sl.start_ms BETWEEN 800 AND "
                        "10000 ORDER BY random() LIMIT 600", (lang,))
    scored = []
    for r in rows:
        if not _has_file(r["local_path"]):
            continue
        words = [t for t in _tokens(r["tokens_json"]) if t.get("isWord")]
        if not 2 <= len(words) <= 15:
            continue
        learning = sum(1 for t in words if states.get(int(t.get("lemmaId") or 0)) == "learning")
        scored.append((-learning, random.random(), r, words))
    scored.sort(key=lambda x: x[:2])
    lines: list[dict[str, Any]] = []
    texts = {x["text"] for x in cards}
    pool: dict[str, list[str]] = {}
    for *_, words in scored:
        for t in words:
            pos = str(t.get("pos") or "").lower()
            if any(c.isalpha() for c in str(t.get("surface") or "")) and len(pool.setdefault(pos, [])) < 200:
                pool[pos].append(str(t["surface"]))
    pool = {k: list(dict.fromkeys(v)) for k, v in pool.items()}
    for _, _, r, words in scored:
        if len(lines) >= limit:
            break
        if r["text"] in texts:
            continue
        texts.add(r["text"])
        h = _hit(ctx, r)
        lines.append({"id": f"line-{r['id']}", "text": h["text"], "translation": h["translation"],
                      "audioPath": h["audioPath"], "mediaId": h["mediaId"], "mediaTitle": h["mediaTitle"],
                      "startMs": h["startMs"], "endMs": h["endMs"],
                      "gap": _gap(words, h["text"], states, ranks),
                      "tiles": _tiles(h["text"], words)})
    half = max(limit - len(lines), limit // 2)  # about half from saved cards, the rest from the videos
    out = cards[:half]
    out += lines[:limit - len(out)]
    every = [w for ws in pool.values() for w in ws]
    if any(" " in x["text"].strip() for x in out):  # spaced language: tiles are the written words (Korean eojeol)
        every = list(dict.fromkeys(w for *_, r, _w in scored[:300] for w in _tiles(r["text"], [])))
    for x in out:
        if x.get("gap"):
            x["gap"]["options"] = _options(x["gap"], pool)
        if x.get("tiles"):  # word bank ("tap what you hear", as in Duolingo): the line's words and a few others
            x["extraTiles"] = random.sample([w for w in every if w not in x["tiles"]],
                                            k=min(3, len([w for w in every if w not in x["tiles"]])))
    random.shuffle(out)
    return {"items": out[:limit]}


def record_practice(ctx: EngineContext, kind: str, correct: bool) -> None:
    """Count a finished drill item for the daily goal."""
    from app.learning.activity import bump

    if kind != "dictation":
        raise ValueError(f"unknown practice kind {kind!r}")
    bump(ctx.db, "dictation")
    if correct:
        bump(ctx.db, "dictation_ok")


def clip_file(ctx: EngineContext, media_id: str, start_ms: int, end_ms: int) -> Path:
    """Audio of a stretch of a local video (cached Opus file)."""
    from app.media import clips
    from app.media.library import media_dirs

    if not 0 <= start_ms < end_ms or end_ms - start_ms > MAX_CLIP_MS:
        raise ValueError("clip range out of bounds")
    src = local_file(ctx, media_id)
    if src is None:
        raise FileNotFoundError("this video has no local file")
    _, cache = media_dirs(ctx)
    key = hashlib.sha1(f"{src}:{src.stat().st_mtime_ns}:{start_ms}:{end_ms}".encode()).hexdigest()[:20]
    out = cache / "clips" / f"{key}.opus"
    if not out.is_file():
        tmp = out.with_suffix(".part.opus")
        clips.cut_audio(src, start_ms, end_ms, tmp)
        tmp.replace(out)
    return out


# -- phrases ------------------------------------------------------------------------------------------
PHRASE_POS = "saved-phrase"  # not "phrase": the Chinese dictionary already tags idioms that way


def save_phrase(ctx: EngineContext, lang: str, text: str) -> dict[str, Any]:
    """Save a multi-word expression as one vocabulary item (state learning); it's highlighted in subtitles."""
    from app.learning import vocab

    text = " ".join(text.split())
    if not 2 <= len(text) <= 120:
        raise ValueError("a phrase is 2–120 characters")
    lid = vocab.upsert_lexeme(ctx.db, lang, text, "", PHRASE_POS)
    vocab.set_state(ctx, lid, "learning", only_from=("unknown",))
    return {"lemmaId": lid, "lang": lang, "text": text, "state": vocab.get_state(ctx.db, lid)}


def list_phrases(ctx: EngineContext, lang: str | None = None) -> list[dict[str, Any]]:
    """Saved phrases (longest first, so overlapping highlights prefer the longer one)."""
    rows = ctx.db.query(
        "SELECT l.id, l.lang, l.lemma, COALESCE(u.state, 'unknown') AS state FROM lexeme l "
        "LEFT JOIN user_word u ON u.lexeme_id=l.id WHERE l.pos=?" + (" AND l.lang=?" if lang else "")
        + " ORDER BY LENGTH(l.lemma) DESC, l.id", (PHRASE_POS, lang) if lang else (PHRASE_POS,))
    return [{"lemmaId": r["id"], "lang": r["lang"], "text": r["lemma"], "state": r["state"]} for r in rows]


def delete_phrase(ctx: EngineContext, lemma_id: int) -> bool:
    """Forget a saved phrase (its cards stay, without the link)."""
    return ctx.db.execute("DELETE FROM lexeme WHERE id=? AND pos=?", (lemma_id, PHRASE_POS)) > 0
