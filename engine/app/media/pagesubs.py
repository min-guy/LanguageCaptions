"""Subtitle files a page lists besides its stream (`<track>` elements, the player's own data, files the player
loaded), which neither the stream nor yt-dlp knows about: anime sites often hand the player 30 tracks in an API
answer while the stream itself has none. The extension sends that list with the download (DownloadRequest
`subtitles`); after the video is saved the engine fetches the ones in the languages you study or read and writes them
next to the video (`<mediaId>.<lang>.vtt`), where `process_media` picks them up like any sidecar file."""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

log = logging.getLogger(__name__)

MAX_FILES = 24
MAX_BYTES = 5 * 1024 * 1024
_EXTS = {"vtt": ".vtt", "srt": ".srt", "ass": ".ass"}


def lang_of(entry: dict[str, Any]) -> str | None:
    """Two-letter language of a listed track: its code, else its label (`Japanese (SDH)`), else words in its file
    name (`track_21_SDH_jpn.vtt`, `…/English.vtt`)."""
    from app.media.downloads import norm_lang

    for v in (entry.get("lang"), entry.get("label")):
        got = norm_lang(v)
        if got:
            return got
    name = unquote(urlsplit(str(entry.get("url") or "")).path.rsplit("/", 1)[-1]).rsplit(".", 1)[0]
    for word in re.split(r"[^A-Za-z]+", name):
        if len(word) == 3 and word.lower() not in ("sdh", "sub", "dub", "sig", "vtt", "srt", "ass"):
            got = norm_lang(word.lower())
            if got:
                return got
        elif len(word) >= 4:
            got = norm_lang(word)
            if got:
                return got
    return None


def pick(entries: list[dict[str, Any]], wanted: list[str], have: set[str]) -> list[tuple[dict[str, Any], str | None]]:
    """The listed tracks worth fetching: wanted languages not already saved from the stream (every listed track of
    such a language: `English` and `English (Dubtitle)` differ), plus a few with no language at all."""
    from app.media.downloads import norm_lang

    want = {w for w in (norm_lang(x) for x in wanted) if w}
    seen: set[str] = set()
    out: list[tuple[dict[str, Any], str | None]] = []
    unknown = 0
    for e in entries:
        url = str(e.get("url") or "")
        if not re.match(r"^https?://", url) or url in seen:
            continue
        seen.add(url)
        lang = lang_of(e)
        if lang is None:
            unknown += 1
            if unknown > 3:
                continue
        elif lang not in want or lang in have:
            continue
        out.append((e, lang))
    first = norm_lang(wanted[0]) if wanted else None
    out.sort(key=lambda p: p[1] != first)
    return out[:MAX_FILES]


def _get(url: str, headers: dict[str, str], transport: Any = None) -> str:
    import httpx

    with httpx.Client(headers=headers, follow_redirects=True, timeout=30, transport=transport) as c, \
            c.stream("GET", url) as r:
        r.raise_for_status()
        body = b""
        for chunk in r.iter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise ValueError("larger than a subtitle file")
    if body.startswith(b"\xef\xbb\xbf"):
        body = body[3:]
    return body.decode("utf-8", "replace")


def fetch(entry: dict[str, Any], page_url: str | None, user_agent: str | None, transport: Any = None) -> tuple[str, str]:
    """(text, format) of one listed track, checked to be subtitles; tries the real address inside a site's proxy
    link first (with the referrer the proxy would send), then the link itself with the page as referrer."""
    from app.media.downloads import unwrap_proxy
    from app.subtitles.parsers import parse_subtitles, sniff_format

    url = str(entry["url"])
    base = {"User-Agent": user_agent} if user_agent else {}
    page = {"Referer": page_url, "Origin": "{0.scheme}://{0.netloc}".format(urlsplit(page_url))} if page_url else {}
    tries: list[tuple[str, dict[str, str]]] = []
    inner = unwrap_proxy(url)
    if inner:
        tries.append((inner[0], {**base, **(inner[1] or page)}))
    tries.append((url, {**base, **page}))
    err: Exception | None = None
    for u, h in tries:
        try:
            text = _get(u, h, transport)
            fmt = sniff_format(text)
            if fmt not in _EXTS:
                raise ValueError(f"not a subtitle file ({fmt or 'unknown format'})")
            parse_subtitles(text, fmt)  # refuses thumbnail-preview tracks and broken files
            return text, fmt
        except Exception as e:  # noqa: BLE001 - next address
            err = e
    raise err or ValueError("no address")


def save(engine: Any, payload: dict[str, Any], video: Path, transport: Any = None) -> int:
    """Write the page's wanted subtitle files next to `video` (still `<mediaId>.<ext>` in the work folder). Never
    fails the download: a track that can't be fetched is logged and skipped. Returns how many were written."""
    from app.media.downloads import _wanted_langs
    from app.media.folders import glob_escape
    from app.media.library import sidecar_subtitles

    entries = [e for e in (payload.get("subtitles") or []) if isinstance(e, dict)]
    if not entries:
        return 0
    have = {lang for _, _, lang in sidecar_subtitles(video) if lang}
    media = engine.media.get(payload.get("mediaId")) or {}
    picked = pick(entries, _wanted_langs(engine, media.get("lang")), have)
    ua = next((v for k, v in (payload.get("headers") or {}).items() if k.lower() == "user-agent"), None)
    hashes = {hashlib.sha1(f.read_bytes()).hexdigest() for f in video.parent.glob(f"{glob_escape(video.stem)}.*")
              if f.suffix.lower() in (".vtt", ".srt", ".ass") and f.is_file()}
    written = 0
    for e, lang in picked:
        try:
            engine.net.guard("download")
            text, fmt = fetch(e, payload.get("pageUrl"), ua, transport)
        except Exception as ex:  # noqa: BLE001
            log.info("page subtitle %s (%s): %s", e.get("url"), e.get("label") or e.get("lang"), ex)
            continue
        digest = hashlib.sha1(text.encode()).hexdigest()
        if digest in hashes:
            continue
        hashes.add(digest)
        stem = f"{video.stem}.{lang}" if lang else f"{video.stem}.page"
        n, dest = 1, video.with_name(stem + _EXTS[fmt])
        while dest.exists():
            n += 1
            dest = video.with_name(f"{stem}.{n}{_EXTS[fmt]}")
        dest.write_text(text, encoding="utf-8")
        written += 1
    log.info("saved %d of %d subtitle files the page lists for %s", written, len(entries), payload.get("mediaId"))
    return written
