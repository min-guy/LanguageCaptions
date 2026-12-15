""""Translate ahead" job: make subtitles if the video has none (optional), then translate them."""

from __future__ import annotations

from typing import Any

KIND = "prepare"
ONE_AT_A_TIME = True  # one video at a time: they share the GPU


def handler(payload: dict[str, Any], ctx: Any) -> dict[str, Any]:
    from app.media.prepare import prepare

    return prepare(payload, ctx)
