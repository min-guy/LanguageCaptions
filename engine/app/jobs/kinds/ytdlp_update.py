"""5F: weekly yt-dlp self-update (sites change often; A12.2 Y2). Needs the network."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from typing import Any

KIND = "ytdlp_update"
NEEDS_NETWORK = True
PREF = "ytdlp:lastUpdate"
WEEK_S = 7 * 24 * 3600


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    import yt_dlp  # type: ignore[import-untyped]

    before = yt_dlp.version.__version__
    uv = shutil.which("uv")
    cmd = ([uv, "pip", "install", "--python", sys.executable, "-U", "yt-dlp"] if uv
           else [sys.executable, "-m", "pip", "install", "-U", "yt-dlp"])
    from app.media import ytdlp_lock

    ctx.progress(0.1, "Updating yt-dlp")
    with ytdlp_lock.updating():  # not under a running download (its imports would fail mid-swap)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
                           check=False)
    if r.returncode != 0:
        raise RuntimeError(f"yt-dlp update failed: {r.stderr[-400:]}")
    if ctx.engine is not None:
        ctx.engine.prefs.set(PREF, time.time())
    after = subprocess.run([sys.executable, "-c", "import yt_dlp;print(yt_dlp.version.__version__)"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", check=False).stdout.strip()
    return {"before": before, "after": after or before}


def due(engine: Any) -> bool:
    """Whether the weekly yt-dlp update is due."""
    last = engine.prefs.get(PREF)
    return not isinstance(last, (int, float)) or time.time() - last > WEEK_S
