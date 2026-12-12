"""Download strategy 3: assemble + remux in-frame-fetched segments (§A6.5). Local only."""

from __future__ import annotations

from typing import Any

KIND = "ingest"
NEEDS_NETWORK = False


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.media.ingest import ingest_job

    return ingest_job(ctx.engine, payload, lambda f, m: (ctx.check_cancelled(), ctx.progress(f, m)))
