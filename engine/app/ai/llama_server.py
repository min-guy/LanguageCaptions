"""llama.cpp `llama-server` process management (4C, §A12.4 M5).

The LLM runs in its own process (second CUDA context). GPU layers come from the placement:
GPU → all layers, OFFLOAD → as many as fit in the VRAM budget, CPU → none. To free VRAM the
process is stopped (unloading inside it is not enough).
"""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx

from app.ai.backend import Placement
from app.ai.registry import RegistryItem

log = logging.getLogger(__name__)


class LlamaServerError(RuntimeError):
    """llama-server is missing, failed to start, or returned an error."""


def binary(*, install: bool = False) -> str:
    """Path of the llama-server binary: the user's own (LLA_LLAMA_SERVER or PATH), else the one the engine
    installed (app/ai/llama_install.py). With `install`, a missing one is installed now."""
    from app.ai import llama_install

    found = llama_install.user_binary() or llama_install.installed_binary()
    if found:
        return str(found)
    if install:
        try:
            return str(llama_install.install())
        except Exception as e:
            raise LlamaServerError(f"llama-server couldn't be installed automatically: {e}") from e
    raise LlamaServerError("llama-server isn't installed yet (the engine installs it with the first translation model)")


def gpu_layers(item: RegistryItem, placement: Placement, vram_budget_gb: float, n_layers: int = 48) -> int:
    """How many layers to offload to the GPU for the given placement and VRAM budget."""
    if placement == Placement.GPU:
        return 999
    if placement == Placement.CPU:
        return 0
    weights = max(0.1, item.entry.requires.weightsGb)
    frac = max(0.0, min(1.0, (vram_budget_gb - 0.6) / weights))  # keep room for KV cache/context
    return int(n_layers * frac)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def spawn_tied(args: list[str], **kw: Any) -> subprocess.Popen[bytes]:
    """Start a child process that ends when this process ends, even after a crash or kill (otherwise a model
    server would keep its GPU memory): Linux parent-death signal; Windows job object that kills on close."""
    if sys.platform.startswith("linux"):
        def tie() -> None:
            import ctypes
            import signal

            ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
        # the signal fires when the *thread* that started the child ends: start it from one thread that lives as
        # long as the process
        return _spawner().submit(lambda: subprocess.Popen(args, preexec_fn=tie, **kw)).result()  # noqa: PLW1509
    proc = subprocess.Popen(args, **kw)
    if sys.platform == "win32":
        _windows_kill_with_parent(proc)
    return proc


_job: Any = None
_pool: Any = None


def _spawner() -> Any:
    global _pool
    if _pool is None:
        from concurrent.futures import ThreadPoolExecutor

        _pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lla-spawner")
    return _pool


def _windows_kill_with_parent(proc: subprocess.Popen[bytes]) -> None:
    """Put the child in a job object whose handle only this process holds: Windows ends the job's processes when
    the handle closes, i.e. when this process exits for any reason."""
    global _job
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        if _job is None:
            class Basic(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class Io(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

            class Extended(ctypes.Structure):
                _fields_ = [("Basic", Basic), ("Io", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            k32.CreateJobObjectW.restype = wintypes.HANDLE
            job = k32.CreateJobObjectW(None, None)
            info = Extended()
            info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))  # ExtendedLimitInformation
            _job = job
        k32.AssignProcessToJobObject(wintypes.HANDLE(_job), wintypes.HANDLE(int(proc._handle)))  # type: ignore[attr-defined]
    except Exception:
        log.debug("could not tie llama-server to this process", exc_info=True)


class LlamaServer:
    """One llama-server child process serving a GGUF model over localhost HTTP."""
    def __init__(self, item: RegistryItem, placement: Placement, *, ctx_size: int = 4096) -> None:
        self.item, self.placement, self.ctx_size = item, placement, ctx_size
        self.port = _free_port()
        self.proc: subprocess.Popen[bytes] | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout: float = 180) -> None:
        from app.ai.availability import vram_budget_gb
        from app.ai.hardware import get_profile

        model = self.item.local_path()
        ngl = gpu_layers(self.item, self.placement, vram_budget_gb(get_profile()))
        args = [binary(install=True), "-m", str(model), "--host", "127.0.0.1", "--port", str(self.port),
                "-c", str(self.ctx_size), "-ngl", str(ngl), "--no-webui", "-np", "1"]
        if self.placement == Placement.CPU:
            args += ["--threads", str(max(1, (os.cpu_count() or 4) - 2))]
        # llama-server logs every request: a pipe nobody reads would fill up and stall it, so log to a file
        import tempfile

        self.log = Path(tempfile.gettempdir()) / f"lla-llama-server-{os.getpid()}.log"
        with open(self.log, "wb") as log:
            self.proc = spawn_tied(args, stdout=subprocess.DEVNULL, stderr=log)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                err = self.log.read_bytes()[-600:].decode(errors="replace") if self.log.exists() else ""
                raise LlamaServerError(f"llama-server exited: {err}")
            try:
                if httpx.get(f"{self.url}/health", timeout=2).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        self.stop()
        raise LlamaServerError("llama-server did not become ready in time")

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def chat_stream(self, messages: list[dict[str, str]], *, max_tokens: int = 512,
                    temperature: float = 0.3) -> Iterator[str]:
        body: dict[str, Any] = {"messages": messages, "stream": True, "max_tokens": max_tokens,
                                "temperature": temperature, "cache_prompt": True}
        with httpx.stream("POST", f"{self.url}/v1/chat/completions", json=body, timeout=300) as r:
            if r.status_code != 200:
                raise LlamaServerError(f"llama-server error {r.status_code}: {r.read()[:300]!r}")
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    delta = json.loads(data)["choices"][0].get("delta", {})
                except (ValueError, KeyError, IndexError):
                    continue
                piece = delta.get("content")
                if piece:
                    yield piece


_server: LlamaServer | None = None
_lock = threading.Lock()


def ensure(item: RegistryItem, placement: Placement) -> LlamaServer:
    """Running server for this model/placement (restarts it when the selection changed)."""
    global _server
    with _lock:
        if _server and _server.alive() and _server.item.id == item.id and _server.placement == placement:
            return _server
        if _server:
            _server.stop()
        _server = LlamaServer(item, placement)
        _server.start()
        return _server


def stop() -> None:
    """Stop the running llama-server, if any."""
    global _server
    with _lock:
        if _server:
            _server.stop()
            _server = None


import atexit

atexit.register(stop)


def status() -> dict[str, Any]:
    """Whether llama-server runs, and which model it serves."""
    s = _server
    return {"running": bool(s and s.alive()), "model": s.item.id if s else None,
            "placement": s.placement.value if s else None}
