"""Job kind registry, auto-discovered from app/jobs/kinds/<kind>.py (each exposes KIND, handler)."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Callable
from typing import Any

from app.jobs import kinds as kinds_pkg

JobHandler = Callable[[dict[str, Any]], dict[str, Any]]


def discover_kinds() -> dict[str, JobHandler]:
    registry: dict[str, JobHandler] = {}
    for info in sorted(pkgutil.iter_modules(kinds_pkg.__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{kinds_pkg.__name__}.{info.name}")
        kind, handler = getattr(mod, "KIND", None), getattr(mod, "handler", None)
        if isinstance(kind, str) and callable(handler):
            if kind in registry:
                raise ValueError(f"duplicate job kind {kind!r}")
            registry[kind] = handler
    return registry
