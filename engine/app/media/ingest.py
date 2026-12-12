"""Download strategy 3 (§A6.5): segments fetched in-frame by the extension, sent as
`ingest.segment` WS chunks, assembled into a local file. Implemented by 6J."""

from __future__ import annotations

from typing import Any


def start_ingest(engine: Any, req: Any) -> tuple[str, str]:
    raise ValueError("strategy 'ingest' is not available yet")
