"""Queue the weekly yt-dlp update on engine start (skipped in tests and when Offline mode is on)."""

from __future__ import annotations

import os
from typing import Any


def setup(ctx: Any) -> None:
    def on_start() -> None:
        from app.jobs.kinds.ytdlp_update import due

        if os.environ.get("LLA_YTDLP_AUTO_UPDATE", "1") == "0":
            return
        try:
            if ctx.settings.get().offlineMode or not due(ctx):
                return
        except Exception:  # noqa: BLE001
            return
        ctx.jobs.enqueue("ytdlp_update", {})

    ctx.extras.setdefault("on_start", []).append(on_start)
