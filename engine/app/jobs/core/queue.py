"""Persistent job queue.

* Jobs live in the `job` table, so they survive restarts: on startup, `running` jobs are put back
  to `queued`.
* Worker threads run handlers from the kind registry (`app/jobs/kinds/<kind>.py`). A kind may
  set `ISOLATION = "process"` to run in a spawned child process; the child reports to this
  process, which does all DB writes (single writer, §A12.6 C1).
* Progress is persisted (throttled) and emitted through `on_event` (-> `job.progress` WS event).
* Jobs needing the network (kind sets `NEEDS_NETWORK = True`, or the handler raises
  `NetworkUnavailable`) wait with status `waiting_network` and are retried when Offline
  mode is switched off or after `retry_interval` seconds (§A13.2 rule 5).
"""

from __future__ import annotations

import logging
import multiprocessing
import queue as stdqueue
import threading
import time
from collections.abc import Callable
from typing import Any

from app.contracts import Job
from app.jobs.core.context import CancelFlag, JobCancelled, JobContext, accepts_context
from app.jobs.core.process import child_main
from app.jobs.registry import JobHandler, discover_kinds, kind_options
from app.net import NetGateway, NetworkUnavailable, is_network_error
from app.store.repos import JobRepo

log = logging.getLogger("lla.jobs")

WAITING_MESSAGE = "Waiting for network"
PROGRESS_WRITE_INTERVAL_S = 0.2


class JobQueue:
    """Persistent job queue: worker threads, retries, cancel, waiting for network."""
    def __init__(
        self,
        repo: JobRepo,
        gateway: NetGateway,
        on_event: Callable[[Job], None] | None = None,
        kinds: dict[str, JobHandler] | None = None,
        workers: int = 2,
        retry_interval: float = 15.0,
    ) -> None:
        self.repo = repo
        self.gateway = gateway
        self.on_event = on_event or (lambda job: None)
        self.kinds = kinds if kinds is not None else discover_kinds()
        self.workers = workers
        self.engine: Any = None  # EngineContext, set by build_context
        self.retry_interval = retry_interval
        self._cv = threading.Condition()
        self._stop = False
        self._threads: list[threading.Thread] = []
        self._cancel: dict[str, CancelFlag] = {}
        self._retry_at: dict[str, float] = {}
        self._running: dict[str, str] = {}  # job id -> kind, for ONE_AT_A_TIME kinds
        self._opts = {k: kind_options(k) for k in self.kinds}
        gateway.add_listener(lambda offline: self.wake())

    # -- lifecycle ----------------------------------------------------------------------
    def start(self) -> None:
        if self._threads:
            return
        self._stop = False
        for job in self.repo.list(("running",), limit=10_000):  # left over from a crash/stop
            self._set(job.id, status="queued", message="Resumed after restart")
        for i in range(self.workers):
            t = threading.Thread(target=self._worker, name=f"job-worker-{i}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = 5.0) -> None:
        with self._cv:
            self._stop = True
            self._cv.notify_all()
        deadline = time.monotonic() + timeout
        for t in self._threads:
            t.join(max(0.0, deadline - time.monotonic()))
        self._threads = []

    def wake(self) -> None:
        with self._cv:
            if not self.gateway.offline:
                self._retry_at.clear()
            self._cv.notify_all()

    # -- public API ---------------------------------------------------------------------
    def enqueue(
        self, kind: str, payload: dict[str, Any] | None = None, media_id: str | None = None
    ) -> Job:
        if kind not in self.kinds:
            raise ValueError(f"unknown job kind {kind!r}")
        with self._cv:  # workers claim under this lock: "queued" is always announced before "running"
            job = self.repo.create(kind, payload or {}, media_id)
            self.on_event(job)
            self._cv.notify_all()
        return job

    def cancel(self, job_id: str) -> Job | None:
        job = self.repo.get(job_id)
        if job is None or job.status in ("done", "failed", "cancelled"):
            return job
        flag = self._cancel.get(job_id)
        if flag is not None:  # running: cooperative / terminate
            flag.set()
            return job
        return self._set(job_id, status="cancelled", message="Cancelled")

    def get(self, job_id: str) -> Job | None:
        return self.repo.get(job_id)

    def result(self, job_id: str) -> dict[str, Any] | None:
        return self.repo.meta(job_id).get("result")

    def wait(self, job_id: str, timeout: float = 10.0) -> Job:
        """Block until the job reaches a terminal state (for tests / CLI)."""
        deadline = time.monotonic() + timeout
        while True:
            job = self.repo.get(job_id)
            if job is None or job.status in ("done", "failed", "cancelled"):
                assert job is not None
                return job
            if time.monotonic() > deadline:
                raise TimeoutError(job_id)
            time.sleep(0.01)

    # -- internals ----------------------------------------------------------------------
    def _set(self, job_id: str, **fields: Any) -> Job | None:
        job = self.repo.update(job_id, **fields)
        if job is not None:
            self.on_event(job)
        return job

    def _claim(self) -> str | None:
        """Pick the next runnable queued job and mark it running."""
        now = time.monotonic()
        for row in self.repo.queued_rows():
            jid, kind = row["id"], row["kind"]
            if kind not in self.kinds:
                self._set(jid, status="failed", error=f"unknown job kind {kind!r}", message="Failed")
                continue
            needs_net = self._opts[kind].needs_network
            if needs_net and self.gateway.offline:
                if row["status"] != "waiting_network":
                    self._set(jid, status="waiting_network", message=WAITING_MESSAGE)
                continue
            if self._retry_at.get(jid, 0.0) > now:
                continue
            if self._opts[kind].one_at_a_time and kind in self._running.values():
                continue
            self._retry_at.pop(jid, None)
            self._cancel[jid] = CancelFlag()
            self._running[jid] = kind
            self._set(jid, status="running", message="Running")
            return str(jid)
        return None

    def _worker(self) -> None:
        while True:
            with self._cv:
                jid = None
                while not self._stop:
                    jid = self._claim()
                    if jid is not None:
                        break
                    self._cv.wait(timeout=min(self.retry_interval, 1.0))
                if self._stop and jid is None:
                    return
                assert jid is not None
                flag = self._cancel[jid]
            try:
                self._run(jid, flag)
            except Exception:
                log.exception("job %s crashed the runner", jid)
                self._set(jid, status="failed", error="internal runner error", message="Failed")
            finally:
                # A job re-queued for the network may already be claimed again by another worker with a new
                # flag: only remove our own.
                with self._cv:
                    if self._cancel.get(jid) is flag:
                        del self._cancel[jid]
                        self._running.pop(jid, None)
                    self._cv.notify_all()

    def _run(self, jid: str, flag: CancelFlag) -> None:
        row = self.repo.get_row(jid)
        kind = row["kind"]
        payload = self.repo.meta(jid).get("payload") or {}
        last_write = [0.0]

        def report(frac: float, msg: str | None) -> None:
            now = time.monotonic()
            if now - last_write[0] < PROGRESS_WRITE_INTERVAL_S and frac < 1.0:
                return
            last_write[0] = now
            fields: dict[str, Any] = {"progress": frac}
            if msg is not None:
                fields["message"] = msg
            self._set(jid, **fields)

        try:
            if self._opts[kind].isolation == "process":
                result = self._run_process(kind, payload, flag, report)
            else:
                fn = self.kinds[kind]
                result = fn(payload, JobContext(jid, report, flag.is_set, self.engine)) \
                    if accepts_context(fn) else fn(payload)
                if flag.is_set():
                    raise JobCancelled()
        except JobCancelled:
            self._set(jid, status="cancelled", message="Cancelled")
        except Exception as exc:  # noqa: BLE001
            if is_network_error(exc) and not isinstance(exc, JobCancelled):
                self._retry_at[jid] = time.monotonic() + self.retry_interval
                self._set(jid, status="waiting_network", message=WAITING_MESSAGE)
            else:
                log.warning("job %s (%s) failed: %s", jid, kind, exc)
                self._set(jid, status="failed", error=f"{type(exc).__name__}: {exc}",
                          message="Failed")
        else:
            self._set(jid, status="done", progress=1.0, message="Done", result=result,
                      clear_error=True)

    def _run_process(
        self, kind: str, payload: dict[str, Any], flag: CancelFlag,
        report: Callable[[float, str | None], None],
    ) -> dict[str, Any]:
        mp = multiprocessing.get_context("spawn")
        q = mp.Queue()
        proc = mp.Process(target=child_main, args=(kind, payload, q), daemon=True)
        proc.start()
        try:
            while True:
                if flag.is_set():
                    raise JobCancelled()
                try:
                    msg = q.get(timeout=0.1)
                except stdqueue.Empty:
                    if not proc.is_alive():
                        raise RuntimeError(f"worker process exited with code {proc.exitcode}") from None
                    continue
                if msg[0] == "progress":
                    report(msg[1], msg[2])
                elif msg[0] == "result":
                    return dict(msg[1])
                elif msg[0] == "cancelled":
                    raise JobCancelled()
                else:
                    if msg[1]:
                        raise NetworkUnavailable(msg[2])
                    raise RuntimeError(msg[2])
        finally:
            if proc.is_alive():
                proc.terminate()
            proc.join(2)
