# ruff: noqa: BLE001  (probing/IO boundaries must never raise)
"""Download job manager: enqueue via ``app.jobs`` when it exposes an enqueue API, else a background thread.

The fallback keeps its own in-memory job table (contract ``Job`` shape) so the routes work before the
persistent job queue (2A) lands. Progress listeners (e.g. a WS broadcaster) can be registered.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from app.contracts import Job

from . import downloader
from .registry import get_registry

log = logging.getLogger(__name__)

KIND = "model.download"
Listener = Callable[[Job], None]


class LocalJobs:
    """In-process tracker of model download jobs when no engine job queue is bound."""
    def __init__(self, max_workers: int = 2) -> None:
        self._jobs: dict[str, Job] = {}
        self._cancel: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="lla-dl")
        self._listeners: list[Listener] = []
        self._by_model: dict[str, str] = {}

    def add_listener(self, fn: Listener) -> None:
        self._listeners.append(fn)

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def active_job_for(self, model_id: str) -> str | None:
        with self._lock:
            jid = self._by_model.get(model_id)
            job = self._jobs.get(jid) if jid else None
            return jid if job and job.status in ("queued", "running", "waiting_network") else None

    def _update(self, job_id: str, **kw: Any) -> None:
        with self._lock:
            job = self._jobs[job_id].model_copy(
                update={**kw, "updatedAt": datetime.now(UTC).isoformat(timespec="seconds")})
            self._jobs[job_id] = job
        for fn in list(self._listeners):
            try:
                fn(job)
            except Exception:
                log.exception("job listener failed")

    def cancel(self, job_id: str) -> None:
        ev = self._cancel.get(job_id)
        if ev:
            ev.set()

    def submit(self, model_id: str) -> str:
        existing = self.active_job_for(model_id)
        if existing:
            return existing
        job_id = f"dl-{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._lock:
            self._jobs[job_id] = Job(id=job_id, kind=KIND, status="queued", progress=0.0,
                                     payload={"modelId": model_id}, createdAt=now, updatedAt=now)
            self._cancel[job_id] = threading.Event()
            self._by_model[model_id] = job_id
        self._pool.submit(self._run, job_id, model_id)
        return job_id

    def _run(self, job_id: str, model_id: str) -> None:
        item = get_registry().get(model_id)
        if item is None:
            self._update(job_id, status="failed", error=f"unknown model {model_id}")
            return
        self._update(job_id, status="running", message=f"Downloading {item.entry.label or model_id}")
        last = [0.0]

        def progress(done: int, total: int | None) -> None:
            frac = min(done / total, 0.999) if total else 0.0
            if frac - last[0] >= 0.01:
                last[0] = frac
                self._update(job_id, progress=round(frac, 3))

        try:
            downloader.download_item(item, progress=progress, cancel=self._cancel[job_id])
            after_download(item)
        except downloader.Cancelled:
            self._update(job_id, status="cancelled", message="Cancelled")
        except Exception as e:  # network down, hash mismatch, disk full, ...
            log.warning("download of %s failed: %s", model_id, e)
            self._update(job_id, status="failed", error=str(e),
                         message="Waiting for network" if isinstance(e, downloader.OfflineError)
                         else None)
        else:
            self._update(job_id, status="done", progress=1.0, message="Installed")

    def wait(self, job_id: str, timeout: float = 30.0) -> Job:
        import time

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            job = self.get(job_id)
            if job and job.status in ("done", "failed", "cancelled"):
                return job
            time.sleep(0.02)
        raise TimeoutError(job_id)


_local = LocalJobs()


def local_jobs() -> LocalJobs:
    """The process-wide LocalJobs instance."""
    return _local


def enqueue_download(model_id: str, ctx: Any = None) -> str:
    """Enqueue a download: persistent job queue (``model.download`` kind) when a context is given,
    else the in-process thread fallback."""
    if ctx is not None and KIND in getattr(ctx.jobs, "kinds", {}):
        return str(ctx.jobs.enqueue(KIND, {"modelId": model_id}).id)
    return _local.submit(model_id)


def download_job_handler(payload: dict[str, Any], ctx: Any = None) -> dict[str, Any]:
    """Body of the ``model.download`` job kind (app/jobs/kinds/model_download.py)."""
    item = get_registry().get(str(payload["modelId"]))
    if item is None:
        raise ValueError(f"unknown model {payload['modelId']}")

    def progress(done: int, total: int | None) -> None:
        if ctx is not None and total:
            ctx.progress(min(done / total, 0.999), f"Downloading {item.entry.label or item.id}")

    downloader.download_item(item, progress=progress)
    after_download(item, None if ctx is None else (lambda f, m: ctx.progress(min(f, 0.999), m)))
    return {"modelId": item.id}


def after_download(item: Any, progress: Any = None) -> None:
    """A model that runs in llama-server brings llama-server with it (app/ai/llama_install.py)."""
    if item.entry.backend != "llamacpp":
        return
    from . import llama_install

    if llama_install.needed():
        llama_install.install(progress)
