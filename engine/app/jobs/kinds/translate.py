""""Translate track" job (4B): NLLB / LLM pre-translation into the help language."""

from __future__ import annotations

from typing import Any

KIND = "translate"


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.subtitles.translate import translate_media

    return translate_media(
        ctx.engine, payload["mediaId"], payload.get("tgt"), force=bool(payload.get("force")),
        progress=lambda f, m: (ctx.check_cancelled(), ctx.progress(f, m)),
    )
