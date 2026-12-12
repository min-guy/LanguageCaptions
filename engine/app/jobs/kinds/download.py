"""Stream download job (§A6.5). Waits in the queue while offline (§A13.2 rule 5)."""

from __future__ import annotations

from typing import Any

KIND = "download"
NEEDS_NETWORK = True


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.media.downloads import download_job

    return download_job(ctx.engine, payload, lambda f, m: (ctx.check_cancelled(), ctx.progress(f, m)))
