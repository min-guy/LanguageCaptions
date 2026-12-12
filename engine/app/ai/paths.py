"""Local folders used by the AI layer. Overridable via env (tests set LLA_DATA_DIR / LLA_MODELS_DIR)."""

from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    """App data folder (LLA_DATA_DIR or the XDG data dir)."""
    env = os.environ.get("LLA_DATA_DIR")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "language-learning-app"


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
