"""AI layer wiring (Phase 4): LLM result cache on the engine DB; stop model processes on shutdown."""

from __future__ import annotations

from typing import Any


def setup(ctx: Any) -> None:
    from app.ai import llm_tasks, runtime

    llm_tasks.bind_cache(ctx.db)
    ctx.extras.setdefault("on_stop", []).append(runtime.shutdown)
