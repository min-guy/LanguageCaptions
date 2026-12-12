"""Echo plug-in (tests, worker smoke checks): serves registry entries whose backend is ``none``."""

from __future__ import annotations

from app.ai.echo_backend import EchoBackend

BACKENDS = {"none": EchoBackend}
