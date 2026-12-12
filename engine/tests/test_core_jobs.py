import threading
import time
from pathlib import Path
from typing import Any

from app.api.common import EngineConfig, build_context
from app.jobs.core import JobContext, JobQueue
from app.net import NetGateway, NetworkUnavailable
from app.store.db import Database
from app.store.repos import JobRepo


def make(tmp_path: Path, kinds: dict[str, Any], gw: NetGateway | None = None) -> tuple[JobQueue, list[Any]]:
    events: list[Any] = []
    q = JobQueue(JobRepo(Database(tmp_path / "app.db")), gw or NetGateway(), events.append,
                 kinds, workers=2, retry_interval=0.05)
    return q, events


def test_progress_and_result(tmp_path: Path) -> None:
    def h(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        for i in range(3):
            ctx.progress((i + 1) / 4, f"step {i}")
        return {"ok": payload["v"]}

    q, events = make(tmp_path, {"k": h})
    q.start()
    try:
        job = q.enqueue("k", {"v": 7})
        done = q.wait(job.id)
    finally:
        q.stop()
    assert done.status == "done" and done.progress == 1.0 and q.result(job.id) == {"ok": 7}
    assert events[0].status == "queued" and events[-1].status == "done"
    assert any(e.status == "running" for e in events)


def test_failure_and_unknown_kind(tmp_path: Path) -> None:
    def boom(payload: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("bad")

    q, _ = make(tmp_path, {"boom": boom})
    q.start()
    try:
        j = q.wait(q.enqueue("boom").id)
        assert j.status == "failed" and "RuntimeError: bad" in (j.error or "")
        try:
            q.enqueue("nope")
            raise AssertionError
        except ValueError:
            pass
    finally:
        q.stop()


def test_survives_restart(tmp_path: Path) -> None:
    gate = threading.Event()

    def slow(payload: dict[str, Any]) -> dict[str, Any]:
        gate.wait(5)
        return {}

    q1, _ = make(tmp_path, {"slow": slow})
    q1.start()
    job = q1.enqueue("slow")
    for _ in range(100):
        if q1.get(job.id) and q1.get(job.id).status == "running":  # type: ignore[union-attr]
            break
        time.sleep(0.02)
    q1.stop(timeout=0.1)  # "crash" with the job still running
    gate.set()
    time.sleep(0.2)
    q2, _ = make(tmp_path, {"slow": lambda p: {"again": True}})
    q2.repo.update(job.id, status="running")  # as if the process died mid-run
    q2.start()
    try:
        assert q2.wait(job.id).status == "done"
    finally:
        q2.stop()


def test_waiting_for_network(tmp_path: Path) -> None:
    gw = NetGateway(offline=True)
    calls: list[int] = []

    def fetch(payload: dict[str, Any]) -> dict[str, Any]:
        calls.append(1)
        gw.guard("test")
        if len(calls) == 1 and not gw.offline:
            raise NetworkUnavailable("no route")
        return {"n": len(calls)}

    fetch.__module__  # noqa: B018
    q, _ = make(tmp_path, {"fetch": fetch}, gw)
    q._opts["fetch"] = type(q._opts["fetch"])(needs_network=True)
    q.start()
    try:
        job = q.enqueue("fetch")
        time.sleep(0.3)
        cur = q.get(job.id)
        assert cur and cur.status == "waiting_network" and cur.message == "Waiting for network"
        assert calls == []
        gw.set_offline(False)  # back online: runs; first attempt hits a network error, retries
        done = q.wait(job.id)
        assert done.status == "done" and len(calls) == 2
    finally:
        q.stop()


def test_cancel_queued(tmp_path: Path) -> None:
    q, _ = make(tmp_path, {"k": lambda p: {}})  # workers not started
    j = q.enqueue("k")
    assert q.cancel(j.id).status == "cancelled"  # type: ignore[union-attr]


def test_process_isolation(tmp_path: Path) -> None:
    ctx = build_context(EngineConfig(data_dir=tmp_path, workers=1, job_retry_interval=0.05))
    ctx.jobs._opts["echo"] = type(ctx.jobs._opts["echo"])(isolation="process")
    ctx.jobs.start()
    try:
        j = ctx.jobs.enqueue("echo", {"a": 2})
        assert ctx.jobs.wait(j.id, 30).status == "done"
        assert ctx.jobs.result(j.id) == {"a": 2}
    finally:
        ctx.jobs.stop()
