"""Start/stop the watch-folder poller with the engine (not in tests: LLA_WATCH_FOLDERS=0)."""

from __future__ import annotations

import os
from typing import Any


def setup(ctx: Any) -> None:
    from app.media.library import FolderWatcher

    watcher = FolderWatcher(ctx, interval=float(os.environ.get("LLA_WATCH_INTERVAL", "60")))
    ctx.extras["folder_watcher"] = watcher
    if os.environ.get("LLA_WATCH_FOLDERS", "1") != "0":
        ctx.extras.setdefault("on_start", []).append(watcher.start)
        ctx.extras.setdefault("on_stop", []).append(watcher.stop)
