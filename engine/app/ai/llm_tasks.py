"""Prompt templates + caching for LLM features (4C Explain/Ask, 4B LLM translation, 4D definitions).

All results that do not depend on a live conversation are cached in `ai_cache`
(key = sha256 of task + model + inputs).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from typing import Any

LANG_NAMES = {"ja": "Japanese", "ko": "Korean", "zh": "Chinese", "vi": "Vietnamese", "de": "German",
              "ru": "Russian", "en": "English",
              # script-specific targets (generated subtitles): what to write, not a language of their own
              "zh-Hans": "Simplified Chinese", "zh-Hant": "Traditional Chinese"}


def name(code: str | None) -> str:
    """English name of a language code, for prompts."""
    return LANG_NAMES.get(code or "", code or "the language")


# -- cache --------------------------------------------------------------------------------------
_db: Any = None


def bind_cache(db: Any) -> None:
    """Use the engine database for the AI answer cache."""
    global _db
    _db = db


def _model_tag() -> str:
    try:
        from app.ai.runtime import _overrides, model_for

        return "override" if "llm" in _overrides else model_for("llm").id
    except Exception:  # noqa: BLE001
        return "none"


def cache_key(task: str, *parts: Any) -> str:
    """Cache key for an LLM task: task name + hashed inputs + model id."""
    raw = json.dumps([task, _model_tag(), *parts], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def cache_get(key: str) -> Any:
    """Cached LLM result, or None."""
    if _db is None:
        return None
    row = _db.query_one("SELECT value FROM ai_cache WHERE key=?", (key,))
    return json.loads(row["value"]) if row else None


def cache_put(key: str, value: Any) -> None:
    """Store an LLM result in the cache."""
    if _db is not None:
        _db.execute(
            "INSERT INTO ai_cache(key, value, created_at) VALUES (?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now')) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )


# -- prompts ------------------------------------------------------------------------------------
def explain_messages(lang: str, line: str, help_lang: str, context: list[str] | None = None) -> list[dict[str, str]]:
    """Chat messages asking the LLM to explain a subtitle line in the help language."""
    ctx = "\n".join(context or [])
    return [
        {"role": "system", "content": (
            f"You are a concise {name(lang)} tutor. Answer in {name(help_lang)}. "
            "Explain the subtitle line for a learner: natural meaning, then each important word or "
            "grammar point (dictionary form, nuance, politeness/register), in short bullet points. "
            "No preamble.")},
        {"role": "user", "content": (f"Previous lines:\n{ctx}\n\n" if ctx else "") + f"Line: {line}"},
    ]


def ask_messages(lang: str, line: str, help_lang: str, question: str,
                 context: list[str] | None = None) -> list[dict[str, str]]:
    """Chat messages for a free-form question about a subtitle line."""
    ctx = "\n".join(context or [])
    return [
        {"role": "system", "content": (
            f"You are a helpful {name(lang)} tutor. Answer in {name(help_lang)}, briefly and "
            "concretely, using the subtitle line as context.")},
        {"role": "user", "content": (f"Context:\n{ctx}\n" if ctx else "")
         + (f"Line: {line}\n\n" if line.strip() else "") + f"Question: {question}"},
    ]


def stream_explain(lang: str, line: str, help_lang: str, *, mode: str = "explain",
                   question: str | None = None, context: list[str] | None = None) -> Iterator[str]:
    """Stream an explanation (cached for mode=explain)."""
    from app.ai import runtime

    if mode == "ask":
        yield from runtime.chat_stream(ask_messages(lang, line, help_lang, question or "", context),
                                       max_tokens=400)
        return
    key = cache_key("explain", lang, line, help_lang)
    cached = cache_get(key)
    if isinstance(cached, str):
        yield cached
        return
    parts: list[str] = []
    for piece in runtime.chat_stream(explain_messages(lang, line, help_lang, context), max_tokens=500):
        parts.append(piece)
        yield piece
    if parts:
        cache_put(key, "".join(parts))


def llm_translate(texts: list[str], src: str, tgt: str) -> list[str]:
    """LLM translation of numbered lines (used when the MT role is served by an LLM)."""
    from app.ai import runtime

    out: list[str] = []
    for i in range(0, len(texts), 20):
        chunk = texts[i:i + 20]
        key = cache_key("translate", src, tgt, chunk)
        cached = cache_get(key)
        if isinstance(cached, list) and len(cached) == len(chunk):
            out += [str(x) for x in cached]
            continue
        numbered = "\n".join(f"{k + 1}. {t}" for k, t in enumerate(chunk))
        reply = runtime.chat_with(runtime.model_for("mt"), [
            {"role": "system", "content": (
                f"Translate each numbered {name(src)} subtitle line into natural {name(tgt)}. "
                "Keep names untranslated. Reply with the same numbering, one line each, nothing else.")},
            {"role": "user", "content": numbered},
        ], max_tokens=60 * len(chunk), temperature=0.1)
        got: dict[int, str] = {}
        for line in reply.splitlines():
            m = re.match(r"\s*(\d+)[.)]\s*(.*)", line)
            if m:
                got[int(m.group(1)) - 1] = m.group(2).strip()
        res = [got.get(k, "") for k in range(len(chunk))]
        cache_put(key, res)
        out += res
    return out


def contextual_definition(lang: str, lemma: str, surface: str, sentence: str, help_lang: str,
                          pivot_gloss: str | None = None) -> str:
    """Chain steps 3–4 (A5.3): pivot-gloss translation with context, else an LLM definition."""
    from app.ai import runtime

    key = cache_key("define", lang, lemma, sentence, help_lang, pivot_gloss)
    cached = cache_get(key)
    if isinstance(cached, str):
        return cached
    if pivot_gloss:
        prompt = (f"The {name(lang)} word '{lemma}' (here '{surface}') has the English gloss: "
                  f"{pivot_gloss}. In the sentence «{sentence}», give the meaning in {name(help_lang)} "
                  "in at most 8 words. Reply with the meaning only.")
    else:
        prompt = (f"In the {name(lang)} sentence «{sentence}», what does '{surface}' (dictionary form "
                  f"'{lemma}') mean? Reply in {name(help_lang)} with a short dictionary-style "
                  "definition (at most 12 words), nothing else.")
    text = runtime.chat([{"role": "user", "content": prompt}], max_tokens=60, temperature=0.1).strip()
    text = text.strip().strip('"').splitlines()[0] if text else ""
    if text:
        cache_put(key, text)
    return text
