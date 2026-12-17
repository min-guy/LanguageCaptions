"""On engine start: a translation/chat model that runs in llama-server is installed but llama-server isn't
(e.g. models downloaded before the engine installed it itself): install it in the background, so the first
translation doesn't stop at "llama-server is not installed". Skipped in tests and when Offline mode is on."""

from __future__ import annotations

import os
from typing import Any


def setup(ctx: Any) -> None:
    def on_start() -> None:
        from app.ai import llama_install

        if os.environ.get("LLA_LLAMA_AUTO_INSTALL", "1") == "0":
            return
        try:
            if ctx.settings.get().offlineMode or not llama_install.needed() or not llama_install.llamacpp_models_installed():
                return
            running = ctx.db.query_one("SELECT id FROM job WHERE kind='llama_install' AND status IN ('queued','running')")
        except Exception:  # noqa: BLE001
            return
        if not running:
            ctx.jobs.enqueue("llama_install", {})

    ctx.extras.setdefault("on_start", []).append(on_start)
