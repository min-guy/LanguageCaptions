"""Errors and limits for the subtitle service (PRODUCTION_PLAN A12.6 C5)."""

from __future__ import annotations

MAX_TRACK_BYTES = 5 * 1024 * 1024  # 5 MB per track
MAX_CUES = 20_000
MAX_CUE_TEXT_CHARS = 2_000


class SubtitleError(ValueError):
    """Raised for unparsable, oversized or otherwise rejected subtitle input."""
