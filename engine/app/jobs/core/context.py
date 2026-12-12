"""What a running job sees: progress reporting, cancellation, the engine context."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any


class JobCancelled(Exception):
    """Raised by `JobContext.check_cancelled()` when the job was cancelled."""


class JobContext:
    """Passed to handlers that accept a second argument."""

    def __init__(
        self,
        job_id: str,
        report: Callable[[float, str | None], None],
        cancelled: Callable[[], bool],
        engine: Any = None,
    ) -> None:
        self.job_id = job_id
        self.engine = engine  # EngineContext (None in process-isolated children)
        self._report = report
        self._cancelled = cancelled

    def progress(self, fraction: float, message: str | None = None) -> None:
        """Report progress in [0, 1] with an optional message (-> `job.progress` event)."""
        self._report(min(1.0, max(0.0, fraction)), message)

    @property
    def cancelled(self) -> bool:
        return self._cancelled()

    def check_cancelled(self) -> None:
        if self._cancelled():
            raise JobCancelled()


def accepts_context(fn: Callable[..., Any]) -> bool:
    """Whether a job handler takes the JobContext argument."""
    import inspect

    try:
        params = [
            p for p in inspect.signature(fn).parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
    except (TypeError, ValueError):
        return False
    return len(params) >= 2


class CancelFlag:
    """Thread-safe cancel flag checked by running jobs."""
    def __init__(self) -> None:
        self._ev = threading.Event()

    def set(self) -> None:
        self._ev.set()

    def is_set(self) -> bool:
        return self._ev.is_set()
