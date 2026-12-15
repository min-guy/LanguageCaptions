"""Job kind registry, auto-discovered from app/jobs/kinds/<kind>.py (each exposes KIND, handler)."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.jobs import kinds as kinds_pkg

# handler(payload) or handler(payload, ctx: app.jobs.core.JobContext); returns a result dict.
JobHandler = Callable[..., dict[str, Any]]


@dataclass(frozen=True)
class KindOptions:
    """Optional module-level attributes of a job kind module."""

    needs_network: bool = False  # NEEDS_NETWORK: wait ("waiting for network") while offline
    isolation: str = "thread"  # ISOLATION: "thread" (default) or "process" (spawned child)
    one_at_a_time: bool = False  # ONE_AT_A_TIME: never run two jobs of this kind together


def kind_options(kind: str) -> KindOptions:
    """Options of a job kind (needs network, runs in a process…)."""
    for info in pkgutil.iter_modules(kinds_pkg.__path__):
        if info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{kinds_pkg.__name__}.{info.name}")
        if getattr(mod, "KIND", None) == kind:
            return KindOptions(
                needs_network=bool(getattr(mod, "NEEDS_NETWORK", False)),
                isolation=str(getattr(mod, "ISOLATION", "thread")),
                one_at_a_time=bool(getattr(mod, "ONE_AT_A_TIME", False)),
            )
    return KindOptions()


def discover_kinds() -> dict[str, JobHandler]:
    """Import app/jobs/kinds/* and collect KIND → handler."""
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
