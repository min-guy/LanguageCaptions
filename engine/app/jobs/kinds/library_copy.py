"""Copy a video into a library folder (the "+" button), then import it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

KIND = "library_copy"


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.media.folders import copy_in

    return copy_in(
        ctx.engine, Path(payload["source"]), payload.get("folder"),
        progress=lambda f, m: (ctx.check_cancelled(), ctx.progress(f, m)),
        move=bool(payload.get("move")),
    )
