"""Import media by URL (yt-dlp "Save for offline", §A6.5 strategy 1)."""

from __future__ import annotations

from typing import Any


def import_url(engine: Any, url: str, lang: str | None = None, title: str | None = None) -> tuple[str, str]:
    """Import from a URL by queueing a download; returns (media_id, job_id)."""
    from app.media.downloads import start_url_download

    return start_url_download(engine, url, lang=lang, title=title)
