"""Local folders used by the AI layer, all under the one app data dir (store.paths). Tests set LLA_DATA_DIR / LLA_MODELS_DIR."""

from __future__ import annotations

import os
from pathlib import Path

from app.store.paths import data_dir

__all__ = ["data_dir", "models_dir", "nearest_existing"]


def models_dir() -> Path:
    """Folder that holds downloaded models."""
    env = os.environ.get("LLA_MODELS_DIR")
    return Path(env).expanduser() if env else data_dir() / "models"


def nearest_existing(path: Path) -> Path:
    """The path itself or its closest existing parent (for disk-space checks)."""
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    return p
