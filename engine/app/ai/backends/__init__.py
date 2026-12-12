# ruff: noqa: BLE001  (probing/IO boundaries must never raise)
"""Backend plug-ins: ``engine/app/ai/backends/<name>.py`` are auto-discovered.

A plug-in module exposes either
  * ``BACKENDS: dict[str, Callable[[], ModelBackend]]``  (registry ``backend`` name -> factory), or
  * ``BACKEND_NAME: str`` plus ``create() -> ModelBackend``.
Heavy imports belong inside the factory (or the module must tolerate being imported in the engine
process): discovery tolerates plug-ins that fail to import and records the error.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
from collections.abc import Callable

from app.ai.backend import ModelBackend

log = logging.getLogger(__name__)

BackendFactory = Callable[[], ModelBackend]


def discover_backends(errors: dict[str, str] | None = None) -> dict[str, BackendFactory]:
    """Import every module in this package and collect its BACKEND_NAME → create factory."""
    found: dict[str, BackendFactory] = {}
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"{__name__}.{info.name}")
        except Exception as e:  # missing optional dependency etc.
            log.warning("backend plug-in %s failed to import: %s", info.name, e)
            if errors is not None:
                errors[info.name] = str(e)
            continue
        table: dict[str, BackendFactory] = dict(getattr(mod, "BACKENDS", {}) or {})
        name, create = getattr(mod, "BACKEND_NAME", None), getattr(mod, "create", None)
        if isinstance(name, str) and callable(create):
            table[name] = create
        for key, factory in table.items():
            if key in found:
                log.warning("duplicate backend %r in %s ignored", key, info.name)
                continue
            found[key] = factory
    return found
