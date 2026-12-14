"""AI-layer state: selected model per role and the Offline-mode flag.

Source of truth is the engine context: selections live in the device profile
(``ctx.device``), Offline mode in the net gateway (``app.net``). Routes call ``bind_engine(ctx)`` so
non-route code (offline status, downloader) can read them. Without a bound context (unit tests,
worker process) a JSON file in the data dir is used for selections and ``LLA_OFFLINE`` / the gateway
flag for Offline mode.
"""

from __future__ import annotations

import json
import os
import threading
from typing import Any

from .paths import data_dir

_lock = threading.RLock()
_ctx: Any = None


def bind_engine(ctx: Any) -> None:
    """Give the AI layer access to the engine's settings (selected models, offline mode)."""
    global _ctx
    _ctx = ctx



def _file() -> Any:
    return data_dir() / "ai_state.json"


def _read() -> dict[str, Any]:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def selected_models() -> dict[str, str]:
    """Selected model id per role."""
    with _lock:
        if _ctx is not None:
            return {str(k): str(v) for k, v in _ctx.device.get_selected_models().items()}
        sel = _read().get("selected", {})
        return {str(k): str(v) for k, v in sel.items()} if isinstance(sel, dict) else {}


def select_model(role: str, model_id: str) -> dict[str, str]:
    """Select a model for a role and persist it; returns the new selection."""
    with _lock:
        sel = selected_models()
        sel[role] = model_id
        if _ctx is not None:
            _ctx.device.set_selected_models(sel)
        else:
            f = _file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"selected": sel}), encoding="utf-8")
        return sel


def offline_mode() -> bool:
    """Whether Offline mode is on."""
    env = os.environ.get("LLA_OFFLINE")
    if env is not None:
        return env.strip().lower() in ("1", "true", "yes", "on")
    if _ctx is not None:
        return bool(_ctx.net.offline)
    from app.net import get_gateway

    return bool(get_gateway().offline)
