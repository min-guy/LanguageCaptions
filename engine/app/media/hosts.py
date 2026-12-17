"""Video hosts whose download page hands out the original file: the link is read from the page's own data, so the
file is fetched straight away (no browser, no buttons, no wait page).

FlixCloud (flixcloud.cc, the player on reanime.cz), checked 2026-12-16: `/d/<code>/__data.json` (SvelteKit page
data, no Cloudflare check) holds the file's id and a download token; `<base>/download/<fileId>?token=…` answers
302 to the file (`dl.spacedl.top/dl/…mkv?exp=…&sig=…`), which accepts ranges. The token is tied to the client's IP
and lasts ~6 h, the file link ~15 min: both are resolved right before the download, on this machine. The file is
the uploader's original (e.g. 1080p REMUX MKV with FLAC audio and subtitles), better than the stream the player gets.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_FLIX = re.compile(r"^https://(?:www\.)?flixcloud\.cc/(?:e|d)/([A-Za-z0-9]{6,32})/?(?:[?#].*)?$")
_TIMEOUT = 20.0


class HostFileError(RuntimeError):
    pass


@dataclass
class HostFile:
    url: str  # the file itself (short-lived)
    filename: str | None
    size: int | None


def host_page(url: str) -> str | None:
    """The host's download page for a player (or download page) URL, or None when it isn't a known host."""
    m = _FLIX.match(url or "")
    return f"https://flixcloud.cc/d/{m.group(1)}" if m else None


def _devalue(arr: list[Any], i: int, depth: int = 0) -> Any:
    """One value of SvelteKit's flattened page data (devalue): objects and lists hold indexes into `arr`."""
    if depth > 20 or not 0 <= i < len(arr):
        return None
    v = arr[i]
    if isinstance(v, dict):
        return {k: _devalue(arr, j, depth + 1) if isinstance(j, int) and not isinstance(j, bool) else None
                for k, j in v.items()}
    if isinstance(v, list):
        if v and isinstance(v[0], str):  # a special type (Date, Map…): not needed here
            return None
        return [_devalue(arr, j, depth + 1) for j in v if isinstance(j, int) and not isinstance(j, bool)]
    return v


def page_data(doc: dict[str, Any]) -> dict[str, Any] | None:
    """The page node with the video and its download (or None)."""
    for node in doc.get("nodes") or []:
        if isinstance(node, dict) and node.get("type") == "data" and isinstance(node.get("data"), list) and node["data"]:
            root = _devalue(node["data"], 0)
            if isinstance(root, dict) and isinstance(root.get("video"), dict) and isinstance(root.get("download"), dict):
                return root
    return None


def file_link(root: dict[str, Any]) -> tuple[str, str | None, int | None]:
    """The token link to the file, from the page data; HostFileError when the host withholds it."""
    video, dl = root["video"], root["download"]
    if dl.get("disabled"):
        raise HostFileError("The host has switched off downloads for this video.")
    base, token, fid = dl.get("base"), dl.get("token"), video.get("fileId")
    if not (isinstance(base, str) and re.match(r"^https://[a-z0-9.-]+\.flixcloud\.cc$", base)
            and isinstance(token, str) and re.match(r"^[\w.-]+$", token) and isinstance(fid, str)
            and re.match(r"^[\w-]+$", fid)):
        raise HostFileError("The host's download page didn't list a download link.")
    size = video.get("sizeBytes")
    return f"{base}/download/{fid}?token={token}", video.get("filename"), size if isinstance(size, int) else None


def resolve(url: str, user_agent: str | None = None, transport: Any = None) -> HostFile:
    """The file behind a host's player/download URL (two requests). Raises HostFileError with a plain message."""
    import httpx

    page = host_page(url)
    if not page:
        raise HostFileError("Not a host whose files can be fetched directly.")
    headers = {"User-Agent": user_agent or "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/140.0 Safari/537.36", "Referer": page}
    with httpx.Client(timeout=_TIMEOUT, headers=headers, follow_redirects=False, transport=transport) as c:
        r = c.get(f"{page}/__data.json", params={"x-sveltekit-invalidated": "01"})
        if r.status_code == 404:
            raise HostFileError("The host no longer has this video.")
        if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
            raise HostFileError(f"The host's download page didn't answer (HTTP {r.status_code}).")
        root = page_data(r.json())
        if not root:
            raise HostFileError("The host's download page has no video on it.")
        link, filename, size = file_link(root)
        r = c.get(link)
        loc = r.headers.get("location", "")
        if r.status_code in (301, 302, 303, 307, 308) and loc.startswith("https://"):
            return HostFile(loc, filename, size)
        if r.status_code == 200 and "video" in r.headers.get("content-type", ""):
            return HostFile(link, filename, size)  # served the file itself
        raise HostFileError(f"The host refused the download link (HTTP {r.status_code}).")
