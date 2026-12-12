"""/lookup resolution: langpack token -> group -> lemma -> dictionary chain steps 1-2 ->
examples from subtitle history -> seenCount (A5.3)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.contracts import LookupExample, LookupRequest, LookupResult, Token
from app.dictionary.service import DictionaryService
from app.langpacks.base import LanguagePack
from app.langpacks.echo import EchoLanguagePack
from app.langpacks.registry import get_pack

if TYPE_CHECKING:
    from app.api.common import EngineContext

MAX_EXAMPLES = 5


def pack_for(lang: str) -> LanguagePack:
    """Language pack for a code, with the whitespace pack as fallback."""
    try:
        return get_pack(lang)
    except KeyError:
        return EchoLanguagePack()


def tokenize_text(
    lang: str, text: str, overrides: list[dict[str, Any]] | None = None
) -> list[Token]:
    """The tokenization path shared by the pipeline and /lookup: normalize, tokenize, `group()` (e.g. German
    separable verbs), then the user's token overrides (merge/split)."""
    from app.learning.vocab import apply_overrides

    pack = pack_for(lang)
    norm = pack.normalize(text)
    tokens = pack.group(pack.tokenize(norm))
    if overrides:  # after group(): a split must not be re-merged by the pack
        tokens = apply_overrides(tokens, norm, overrides)
    return tokens


def get_dictionary(ctx: EngineContext) -> DictionaryService:
    """The shared DictionaryService for the engine."""
    svc = ctx.extras.get("dictionary")
    if svc is None or (not svc.available and svc.path.is_file()):
        svc = DictionaryService()
        ctx.extras["dictionary"] = svc
    return svc  # type: ignore[no-any-return]


def effective_help_lang(ctx: EngineContext, requested: str | None) -> str:
    """Help language for a request: the requested one or the settings default."""
    return requested or ctx.settings.get().helpLang or "en"


def find_examples(ctx: EngineContext, lang: str, tok: Token, exclude_text: str) -> list[LookupExample]:
    """Lines from subtitle history whose token list contains the lemma (else the surface text)."""
    import json

    needles = [json.dumps(tok.lemma, ensure_ascii=False)[1:-1]]
    if tok.surface != tok.lemma:
        needles.append(tok.surface)
    out: list[LookupExample] = []
    seen: set[str] = {exclude_text}
    for n in needles:
        esc = n.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = ctx.db.query(
            "SELECT sl.text, sl.start_ms, m.id AS mid, COALESCE(m.title, m.id) AS title "
            "FROM subtitle_line sl JOIN subtitle_track st ON st.id=sl.track_id "
            "JOIN media m ON m.id=st.media_id "
            "WHERE st.lang=? AND sl.text LIKE ? ESCAPE '\\' ORDER BY sl.id DESC LIMIT 40",
            (lang, f"%{esc}%"),
        )
        for r in rows:
            if r["text"] in seen:
                continue
            seen.add(r["text"])
            out.append(LookupExample(
                cueText=r["text"], mediaTitle=r["title"], mediaId=r["mid"], startMs=r["start_ms"]
            ))
            if len(out) >= MAX_EXAMPLES:
                return out
    return out


def compound_entries(
    ctx: EngineContext, pack: LanguagePack, lang: str, word: str, help_lang: str
) -> tuple[list[Any], list[str]]:
    """No entry for a compound (German Stromrechnung): one entry glossing each part (Strom + Rechnung)."""
    from app.contracts import DictEntry, DictSense

    parts_of = getattr(pack, "compound_parts", None)
    parts = parts_of(word) if parts_of else None
    if not parts:
        return [], []
    glosses: list[str] = []
    for part in parts:
        hit = get_dictionary(ctx).lookup(lang, part, help_lang, surface=part)
        senses = [s.gloss for e in hit.entries for s in e.senses][:2]
        if not senses:
            return [], []  # a part we can't explain would make the whole gloss misleading
        glosses.append(f"{part}: {'; '.join(senses)}")
    sense = DictSense(gloss=" + ".join(glosses), glossLang=help_lang, source="compound")  # type: ignore[arg-type]
    return [DictEntry(lemma=word, senses=[sense])], ["compound"]


def lookup(ctx: EngineContext, req: LookupRequest) -> LookupResult | None:
    """None when `tokenIndex` is out of range."""
    from app.learning import vocab

    overrides = vocab.list_overrides(ctx.db, req.lang)
    tokens = tokenize_text(req.lang, req.cueText, overrides)
    if not 0 <= req.tokenIndex < len(tokens):
        return None
    tok = tokens[req.tokenIndex]
    help_lang = effective_help_lang(ctx, req.helpLang)
    pack = pack_for(req.lang)

    entries: list[Any] = []
    chain: list[Any] = []
    lemma_id: int | None = None
    state = "unknown"
    seen = 0
    examples: list[LookupExample] = []
    if tok.isWord:
        reading = pack.reading(tok)
        lemma_id = vocab.upsert_lexeme(ctx.db, req.lang, tok.lemma, tok.reading or reading or "", tok.pos or "")
        vocab.record_lookup(ctx, lemma_id)
        state = vocab.get_state(ctx.db, lemma_id)
        seen = vocab.seen_count(ctx.db, lemma_id)
        hit = get_dictionary(ctx).lookup(
            req.lang, tok.lemma, help_lang, reading=reading, surface=tok.surface
        )
        from app.dictionary import ai_chain

        entries, chain = ai_chain.complete(
            ctx, hit, lang=req.lang, lemma=tok.lemma, surface=tok.surface, sentence=req.cueText,
            help_lang=help_lang, reading=reading,
        )
        if not entries:
            entries, chain = compound_entries(ctx, pack, req.lang, tok.lemma or tok.surface, help_lang)
        examples = find_examples(ctx, req.lang, tok, req.cueText)
        note = pack.inflection_note(tok, help_lang)
        tok = tok.model_copy(update={"reading": tok.reading or reading, "inflection": note or tok.inflection})
    out_tok = tok.model_copy(update={"lemmaId": lemma_id, "state": state if tok.isWord else None})
    return LookupResult(token=out_tok, entries=entries, sourceChain=chain, seenCount=seen, examples=examples)
