""""Card translation" job: a card saved with a merged multi-line translation gets its own line translated."""

from __future__ import annotations

from typing import Any

KIND = "card_translation"


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.learning.card_translation import retranslate

    return retranslate(ctx.engine, str(payload["cardId"]))
