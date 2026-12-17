"""Install llama-server (app/ai/llama_install.py) in the background. Waits in the queue while offline."""

from __future__ import annotations

from typing import Any

KIND = "llama_install"
NEEDS_NETWORK = True


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.ai import llama_install

    if not llama_install.needed():
        return {"skipped": "llama-server is already installed"}
    exe = llama_install.install(lambda f, m: (ctx.check_cancelled(), ctx.progress(min(f, 0.999), m)))
    return {"binary": str(exe), "build": llama_install.BUILD}
