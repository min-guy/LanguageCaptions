"""Definition chain steps 3–4 (4D, A5.3).

3. ``pivot_llm``: no gloss in the help language, but English glosses exist → the LLM translates
   the English gloss into the help language, using the sentence for sense selection.
4. ``llm``: nothing in any dictionary → contextual LLM definition.
Results are cached in `ai_cache` (`app.ai.llm_tasks`). Without an installed LLM the chain stops
at step 2 (offline-safe; never raises).
"""

from __future__ import annotations

import logging
from typing import Any

from app.contracts import DictEntry, DictSense

log = logging.getLogger(__name__)


def llm_ready() -> bool:
    """Whether a local LLM is available for dictionary fallbacks."""
    from app.ai import runtime

    if "llm" in runtime._overrides:
        return True
    try:
        runtime.model_for("llm")
        return True
    except Exception:  # noqa: BLE001
        return False


def complete(ctx: Any, hit: Any, *, lang: str, lemma: str, surface: str, sentence: str,
             help_lang: str, reading: str | None = None) -> tuple[list[DictEntry], list[str]]:
    """Return (entries, source_chain) for steps 3–4, or the hit's own when not needed/possible."""
    if hit.entries or not llm_ready():
        return list(hit.entries), list(hit.source_chain)
    from app.ai import llm_tasks

    llm_tasks.bind_cache(ctx.db)
    pivot = [s.gloss for e in (hit.pivot_entries or []) for s in e.senses][:6]
    try:
        text = llm_tasks.contextual_definition(lang, lemma, surface, sentence, help_lang,
                                               "; ".join(pivot) if pivot else None)
    except Exception as e:  # noqa: BLE001  (LLM failure must not break lookups)
        log.warning("AI definition failed: %s", e)
        return list(hit.entries), list(hit.source_chain)
    if not text:
        return list(hit.entries), list(hit.source_chain)
    source = "pivot_llm" if pivot else "llm"
    entry = DictEntry(lemma=lemma, reading=reading or None,
                      senses=[DictSense(gloss=text, glossLang=help_lang, source=source)])  # type: ignore[arg-type]
    return [entry], [*hit.source_chain, source]
