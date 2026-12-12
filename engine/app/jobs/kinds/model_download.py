"""Model/asset download job (2E). Waits in the queue while offline (A13.2 rule 5)."""

from __future__ import annotations

from typing import Any

from app.ai.downloads import KIND as _KIND
from app.ai.downloads import download_job_handler

KIND = _KIND
NEEDS_NETWORK = True


def handler(payload: dict[str, Any], ctx: Any = None) -> dict[str, Any]:
    return download_job_handler(payload, ctx)
