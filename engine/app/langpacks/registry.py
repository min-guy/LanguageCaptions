"""Discovers language packs in app/langpacks/<code>/ subpackages exposing `PACK`."""

from __future__ import annotations

import importlib
import pkgutil
from functools import lru_cache

from .base import LanguagePack


@lru_cache(maxsize=1)
def discover() -> dict[str, LanguagePack]:
    """Import every language pack and index them by code."""
    from app import langpacks

    packs: dict[str, LanguagePack] = {}
    for info in pkgutil.iter_modules(langpacks.__path__):
        if not info.ispkg:
            continue
        mod = importlib.import_module(f"{langpacks.__name__}.{info.name}")
        pack = getattr(mod, "PACK", None)
        if pack is not None:
            packs[pack.code] = pack
    return packs


def get_pack(code: str) -> LanguagePack:
    """Language pack for a code (KeyError if none)."""
    try:
        return discover()[code]
    except KeyError:
        raise KeyError(f"no language pack for {code!r}") from None


def reset() -> None:
    """Forget loaded packs (tests)."""
    discover.cache_clear()
