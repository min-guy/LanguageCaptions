""""Make missing subtitles" job: a language the video has no subtitles in, written from two it has."""

from __future__ import annotations

from typing import Any

KIND = "generate_subs"


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.subtitles.generate import generate_track

    return generate_track(
        ctx.engine, payload["mediaId"], payload["lang"], script=payload.get("script"),
        sources=payload.get("sources"),
        progress=lambda f, m: (ctx.check_cancelled(), ctx.progress(f, m)),
    )
