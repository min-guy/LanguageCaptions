"""Child-process entry for jobs whose kind sets `ISOLATION = "process"`.

The child never touches the database: it reports progress/results over a queue and the parent
(the single writer, §A12.6 C1) persists them.
"""

from __future__ import annotations

from typing import Any

from app.jobs.core.context import JobCancelled, JobContext, accepts_context


def child_main(kind: str, payload: dict[str, Any], q: Any) -> None:
    """Entry point of a job that runs in its own process."""
    from app.jobs.registry import discover_kinds
    from app.net import is_network_error

    try:
        fn = discover_kinds()[kind]
        if accepts_context(fn):
            ctx = JobContext(
                "child", lambda frac, msg: q.put(("progress", frac, msg)), lambda: False
            )
            result = fn(payload, ctx)
        else:
            result = fn(payload)
        q.put(("result", result))
    except JobCancelled:
        q.put(("cancelled",))
    except BaseException as exc:  # noqa: BLE001
        q.put(("error", is_network_error(exc), f"{type(exc).__name__}: {exc}"))
