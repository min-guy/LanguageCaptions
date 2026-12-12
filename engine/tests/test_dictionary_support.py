"""Shared helper: builds the fixture dict.db with the data-pipeline package (no network)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

PIPELINE_SRC = Path(__file__).resolve().parents[2] / "data-pipeline" / "src"


def pipeline_module(name: str) -> Any:
    import importlib

    if str(PIPELINE_SRC) not in sys.path:
        sys.path.insert(0, str(PIPELINE_SRC))
    return importlib.import_module(f"dictpipe.{name}")


def build_fixture(path: Path) -> Path:
    return Path(pipeline_module("fixture").build_fixture_db(path))
