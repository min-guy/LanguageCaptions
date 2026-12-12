"""llama.cpp `llama-server` process management (4C, §A12.4 M5).

The LLM runs in its own process (second CUDA context). GPU layers come from the placement:
GPU → all layers, OFFLOAD → as many as fit in the VRAM budget, CPU → none. To free VRAM the
process is stopped (unloading inside it is not enough).
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx

from app.ai.backend import Placement
from app.ai.registry import RegistryItem


class LlamaServerError(RuntimeError):
    """llama-server is missing, failed to start, or returned an error."""


def binary() -> str:
    """Path of the llama-server binary (env override, models dir, then PATH)."""
    for cand in (os.environ.get("LLA_LLAMA_SERVER"), "llama-server", "llama.cpp-server"):
        if cand and (shutil.which(cand) or Path(cand).is_file()):
            return shutil.which(cand) or cand
    raise LlamaServerError(
        "llama-server is not installed (Arch/CachyOS: `sudo pacman -S llama-cpp ggml-cuda`, or set LLA_LLAMA_SERVER)"
    )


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
        args = [binary(), "-m", str(model), "--host", "127.0.0.1", "--port", str(self.port),
                "-c", str(self.ctx_size), "-ngl", str(ngl), "--no-webui", "-np", "1"]
        if self.placement == Placement.CPU:
            args += ["--threads", str(max(1, (os.cpu_count() or 4) - 2))]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                err = self.proc.stderr.read().decode(errors="replace")[-600:] if self.proc.stderr else ""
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


def status() -> dict[str, Any]:
    """Whether llama-server runs, and which model it serves."""
    s = _server
    return {"running": bool(s and s.alive()), "model": s.item.id if s else None,
            "placement": s.placement.value if s else None}
