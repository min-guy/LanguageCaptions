"""Engine plug-ins (working rule 6: no shared registry files).

Every module `app/plugins/<name>.py` exposing `setup(ctx: EngineContext) -> None` is imported in
name order when the engine context is built, so features can register hub hooks, track
processors, WS handlers and providers without editing core files.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
from typing import Any

log = logging.getLogger(__name__)


def setup_plugins(ctx: Any) -> list[str]:
    """Run setup(ctx) of every module in app/plugins; returns their names."""
    loaded: list[str] = []
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        if info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{info.name}")
        setup = getattr(mod, "setup", None)
        if callable(setup):
            setup(ctx)
            loaded.append(info.name)
    return loaded
