# ruff: noqa: BLE001, S110  (probing/IO boundaries must never raise)
"""AI worker process: one process (one CUDA context) hosting all model backends (A12.4 M5).

The engine talks to it through ``WorkerClient`` (request/response queues, spawn start method so CUDA is
never forked). Ops: ``ping``, ``backends``, ``load``, ``run``, ``unload``, ``status``, ``shutdown``.
The child owns a ``GPUScheduler``; plug-in backends come from ``app.ai.backends`` auto-discovery.
Specs/jobs/results must be picklable (specs travel as ``model_dump`` dicts).
"""

from __future__ import annotations

import itertools
import logging
import multiprocessing as mp
import os
import queue
import threading
import time
from concurrent.futures import Future
from typing import Any

from app.contracts import ModelRegistryEntry

from .backend import ModelBackend, Placement
from .scheduler import GPUScheduler, NvmlVramProbe

log = logging.getLogger(__name__)


class WorkerError(RuntimeError):
    """The AI worker reported an error for a request."""


def _exit_with_parent(interval: float = 2.0) -> threading.Thread | None:
    """Ends this worker when the engine that spawned it is gone. ``daemon=True`` only covers a clean engine exit;
    after a crash or kill the worker would otherwise block on its queue forever, holding its GPU memory."""
    parent = mp.parent_process()
    if parent is None:
        return None

    def watch() -> None:
        while parent.is_alive():
            time.sleep(interval)
        os._exit(0)

    t = threading.Thread(target=watch, daemon=True, name="lla-ai-worker-watchdog")
    t.start()
    return t


def _serve(req: Any, resp: Any, config: dict[str, Any]) -> None:
    from .backends import discover_backends
    from .offline import setup_offline_env

    setup_offline_env()
    _exit_with_parent()
    errors: dict[str, str] = {}
    factories = discover_backends(errors)
    vram = float(config.get("vram_gb", 0.0))
    # Measured free VRAM (respects other processes' usage).
    probe = NvmlVramProbe() if vram > 0 and config.get("measure_free_vram", True) else None
    sched = GPUScheduler(vram, reserve_gb=float(config.get("reserve_gb", 0.5)),
                         probe=probe if probe is not None and probe.available else None)

    def make(spec: ModelRegistryEntry) -> ModelBackend:
        if spec.backend not in factories:
            raise WorkerError(f"no backend plug-in for {spec.backend!r}")
        return factories[spec.backend]()

    sched.factory = make
    while True:
        msg = req.get()
        op, rid = msg["op"], msg["id"]
        try:
            if op == "shutdown":
                sched.unload_all()
                resp.put({"id": rid, "ok": True, "result": None})
                return
            if op == "ping":
                result: Any = "pong"
            elif op == "backends":
                result = {"backends": sorted(factories), "errors": errors}
            elif op == "status":
                result = {"loaded": sched.snapshot(), "usedGb": sched.used_gb}
            elif op in ("load", "run"):
                spec = ModelRegistryEntry.model_validate(msg["spec"])
                placement = Placement(msg.get("placement", "gpu"))
                if op == "load":
                    sched.ensure_loaded(spec, placement)
                    result = True
                else:
                    with sched.use(spec, placement) as b:
                        result = b.run(msg["job"])
            elif op == "unload":
                result = sched.unload(msg["model"])
            else:
                raise WorkerError(f"unknown op {op!r}")
            resp.put({"id": rid, "ok": True, "result": result})
        except Exception as e:
            resp.put({"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}"})


class WorkerClient:
    """Parent-side handle of the AI worker process: request/response over queues."""
    def __init__(self, vram_gb: float = 0.0, reserve_gb: float = 0.5, *, measure_free_vram: bool = True) -> None:
        """`measure_free_vram=False`: plan against `vram_gb` alone, not the GPU's free memory right now (tests)."""
        self._config = {"vram_gb": vram_gb, "reserve_gb": reserve_gb, "measure_free_vram": measure_free_vram}
        self._ctx = mp.get_context("spawn")
        self._proc: Any = None
        self._req: Any = None
        self._resp: Any = None
        self._pending: dict[int, Future[Any]] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.is_alive()

    def start(self) -> None:
        if self.alive:
            return
        self._req, self._resp = self._ctx.Queue(), self._ctx.Queue()
        self._proc = self._ctx.Process(
            target=_serve, args=(self._req, self._resp, self._config), daemon=True, name="lla-ai-worker")
        self._proc.start()
        self._stop.clear()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        while not self._stop.is_set():
            try:
                m = self._resp.get(timeout=0.2)
            except queue.Empty:
                if self._proc is not None and not self._proc.is_alive():
                    self._fail_all("AI worker exited")
                    return
                continue
            with self._lock:
                fut = self._pending.pop(m["id"], None)
            if fut is None:
                continue
            if m["ok"]:
                fut.set_result(m["result"])
            else:
                fut.set_exception(WorkerError(m["error"]))

    def _fail_all(self, why: str) -> None:
        with self._lock:
            pend, self._pending = self._pending, {}
        for f in pend.values():
            f.set_exception(WorkerError(why))

    def call(self, op: str, timeout: float = 60.0, **kw: Any) -> Any:
        if not self.alive:
            raise WorkerError("AI worker is not running")
        rid = next(self._ids)
        fut: Future[Any] = Future()
        with self._lock:
            self._pending[rid] = fut
        self._req.put({"id": rid, "op": op, **kw})
        return fut.result(timeout)

    def load(self, spec: ModelRegistryEntry, placement: Placement = Placement.GPU) -> None:
        self.call("load", spec=spec.model_dump(), placement=placement.value)

    def run(self, spec: ModelRegistryEntry, job: Any, placement: Placement = Placement.GPU,
            timeout: float = 600.0) -> Any:
        return self.call("run", timeout, spec=spec.model_dump(), placement=placement.value, job=job)

    def stop(self) -> None:
        if self.alive:
            try:
                self.call("shutdown", timeout=10)
            except Exception:
                pass
            self._proc.join(5)
            if self._proc.is_alive():
                self._proc.terminate()
        self._stop.set()
        self._fail_all("AI worker stopped")
