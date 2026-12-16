"""6D: episode identity from page titles, so the same episode on two mirrors is one media item.

`parse_title` understands "S01E03", "EP 3", "Episode 3", "第3集/話/话", "3화", "Folge 3", "Серия 3", "Tập 3".
`episode_key` = normalized series name + season + episode. Sessions of `site`/`generic` media with a key
that matches an existing media item are linked to it (tracks, cards and progress are shared by the group).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

EP_PATTERNS = [
    re.compile(r"\bS(?P<s>\d{1,2})\s*[ ._-]?\s*E(?P<e>\d{1,4})\b", re.IGNORECASE),
    re.compile(r"\b(?:season|staffel|сезон|mùa)\s*(?P<s>\d{1,2}).{0,12}?(?:episode|ep|folge|серия|tập)\.?\s*(?P<e>\d{1,4})", re.IGNORECASE),
    re.compile(r"\b(?:episode|ep|eps|e)\.?\s*(?P<e>\d{1,4})\b", re.IGNORECASE),
    re.compile(r"第\s*(?P<e>\d{1,4})\s*[集話话回]"),
    re.compile(r"(?P<e>\d{1,4})\s*화"),
    re.compile(r"\bFolge\s*(?P<e>\d{1,4})\b", re.IGNORECASE),
    re.compile(r"(?:Серия|серия)\s*(?P<e>\d{1,4})|(?P<e2>\d{1,4})\s*(?:серия|Серия)"),
    re.compile(r"\bTập\s*(?P<e>\d{1,4})\b", re.IGNORECASE),
]
SEASON_PATTERNS = [
    re.compile(r"\b(?:season|staffel|сезон|mùa)\s*(?P<s>\d{1,2})\b", re.IGNORECASE),
    re.compile(r"第\s*(?P<s>\d{1,2})\s*[季期]"),
    re.compile(r"(?P<s>\d{1,2})\s*기"),
    re.compile(r"\b(?P<s>\d{1,2})(?:st|nd|rd|th)\s+season\b", re.IGNORECASE),
]
NOISE = re.compile(
    r"\b(watch|online|free|full|hd|1080p|720p|480p|sub(bed)?|dub(bed)?|eng(lish)?|vietsub|thuyết minh|"
    r"смотреть|онлайн|бесплатно|в хорошем качестве|stream|streaming|kostenlos|anschauen|ansehen|"
    r"vostfr|raw)\b|[\[\(【（].*?[\]\)】）]",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TitleInfo:
    """What a title says: series, season, episode, language hints."""
    series: str
    season: int | None
    episode: int | None


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    s = re.sub(r"[\W_]+", " ", s, flags=re.UNICODE)
    return re.sub(r"\s+", " ", s).strip()


def parse_title(title: str) -> TitleInfo:
    """Parse series/season/episode out of a title (several languages)."""
    t = unicodedata.normalize("NFKC", title)
    # site suffixes: "Show Ep 3 - SiteName" / "… | SiteName"
    parts = re.split(r"\s+[|–—]\s+|\s+-\s+(?=[^-]*$)", t)
    episode = season = None
    cut = len(t)
    for p in EP_PATTERNS:
        m = p.search(t)
        if m:
            g = m.groupdict()
            episode = int(g.get("e") or g.get("e2") or 0) or None
            if g.get("s"):
                season = int(g["s"])
            cut = min(cut, m.start())
            break
    if season is None:
        for p in SEASON_PATTERNS:
            m = p.search(t)
            if m:
                season = int(m.group("s"))
                cut = min(cut, m.start())
                break
    series = t[:cut] if cut < len(t) else (parts[0] if parts else t)
    series = NOISE.sub(" ", series)
    series = re.sub(r"[-–—:|]+\s*$", "", series.strip())
    return TitleInfo(series=_norm(series), season=season, episode=episode)


def episode_key(title: str) -> str | None:
    """Key shared by all copies of one episode, or None."""
    info = parse_title(title)
    if not info.series or info.episode is None:
        return None
    return f"{info.series}|s{info.season or 1}|e{info.episode}"


def auto_link(engine: Any, media_id: str, title: str | None) -> str | None:
    """Link `media_id` to an existing media item with the same episode key; returns the canonical id."""
    from app.media import identity

    key = episode_key(title or "")
    if not key:
        return None
    row = engine.db.query_one(
        "SELECT media_id FROM media_alias WHERE url_pattern='key:episode' AND title_norm=? AND media_id<>? "
        "ORDER BY rowid LIMIT 1",
        (key, media_id),
    )
    if not engine.db.query_one(
        "SELECT 1 FROM media_alias WHERE media_id=? AND url_pattern='key:episode'", (media_id,)
    ):
        engine.db.execute(
            "INSERT INTO media_alias(media_id, url_pattern, title_norm) VALUES (?,?,?)",
            (media_id, "key:episode", key),
        )
    if row is None or identity.kept_apart(engine, media_id, row["media_id"]):
        return None
    if identity.canonical(engine, media_id) == identity.canonical(engine, row["media_id"]):
        return identity.canonical(engine, media_id)
    return identity.link(engine, media_id, row["media_id"], relation="mirror")
