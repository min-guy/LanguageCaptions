"""Echo job kind, for tests."""

from __future__ import annotations

from typing import Any

KIND = "echo"


def handler(payload: dict[str, Any]) -> dict[str, Any]:
    return payload
