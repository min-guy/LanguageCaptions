"""On engine start, queue a re-translation of cards saved with a merged multi-line translation."""

from __future__ import annotations

import logging
import threading
from typing import Any

log = logging.getLogger(__name__)


def setup(ctx: Any) -> None:
    def on_start() -> None:
        def run() -> None:
            from app.learning.card_translation import repair_all

            try:
                repair_all(ctx)
            except Exception:
                log.debug("card translation repair failed", exc_info=True)
        threading.Thread(target=run, name="card-translation-repair", daemon=True).start()

    ctx.extras.setdefault("on_start", []).append(on_start)
