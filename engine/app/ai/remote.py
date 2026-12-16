"""8B: send speech recognition, translation and LLM work to another computer on the LAN.

That computer runs the engine with `--worker` (see MAINTAINING.md) and shows a pairing code; pairing here stores
its address and token (prefs `remote_worker`). For each role ticked, `runtime` sends the work there while it
answers, and falls back to this computer's own model when it does not (it is checked again after a minute).
Only addresses on this network are accepted, and they stay reachable in Offline mode (see `net.lan_addresses`).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.net import NetworkUnavailable, gateway, lan_addresses

log = logging.getLogger(__name__)

PREF = "remote_worker"
ROLES = ("asr", "mt", "llm")
RETRY_S = 60.0


class RemoteError(RuntimeError):
    """The worker could not do it (unreachable, refused, no model): use this computer's model."""


@dataclass
class Worker:
    url: str  # e.g. http://192.168.1.20:8765
    token: str
    roles: list[str] = field(default_factory=lambda: list(ROLES))

    def _client(self, timeout: float) -> httpx.Client:
        return gateway.client(base_url=self.url.rstrip("/") + "/api/v1", timeout=timeout,
                              headers={"Authorization": f"Bearer {self.token}"})

    def _call(self, method: str, path: str, *, timeout: float = 30, **kw: Any) -> httpx.Response:
        try:
            with self._client(timeout) as c:
                r = c.request(method, path, **kw)
        except (httpx.TransportError, NetworkUnavailable) as e:
            _down(str(e))
            raise RemoteError(f"the other computer did not answer: {e}") from e
        if r.status_code >= 400:
            raise RemoteError(f"the other computer refused ({r.status_code}): {r.text[:200]}")
        return r

    def info(self) -> dict[str, Any]:
        return dict(self._call("GET", "/worker/info", timeout=5).json())

    def translate(self, texts: list[str], src: str, tgt: str, timeout: float) -> list[str]:
        r = self._call("POST", "/worker/translate", json={"texts": texts, "src": src, "tgt": tgt}, timeout=timeout)
        out = list(r.json()["texts"])
        if len(out) != len(texts):
            raise RemoteError("the other computer returned a different number of lines")
        return out

    def transcribe(self, audio_path: str, lang: str | None, word_timestamps: bool, timeout: float) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as d:
            body = _compressed(Path(audio_path), Path(d))
            params: dict[str, Any] = {"wordTimestamps": str(word_timestamps).lower()}
            if lang:
                params["lang"] = lang
            r = self._call("POST", "/worker/transcribe", content=body.read_bytes(), params=params, timeout=timeout,
                           headers={"Content-Type": "application/octet-stream"})
        return dict(r.json())

    def chat_stream(self, messages: list[dict[str, str]], max_tokens: int, temperature: float) -> Iterator[str]:
        try:
            with self._client(600) as c, c.stream(
                "POST", "/worker/chat", json={"messages": messages, "maxTokens": max_tokens, "temperature": temperature}
            ) as r:
                if r.status_code >= 400:
                    r.read()
                    raise RemoteError(f"the other computer refused ({r.status_code}): {r.text[:200]}")
                yield from r.iter_text()
        except (httpx.TransportError, NetworkUnavailable) as e:
            _down(str(e))
            raise RemoteError(f"the other computer did not answer: {e}") from e


def _compressed(src: Path, folder: Path) -> Path:
    """FLAC of the audio (about half the size of WAV) when ffmpeg can make it, else the file itself."""
    exe = shutil.which("ffmpeg")
    if exe is None:
        return src
    out = folder / "a.flac"
    r = subprocess.run([exe, "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                        str(out)], capture_output=True, timeout=600, check=False)
    return out if r.returncode == 0 and out.is_file() and out.stat().st_size else src


# -- state -------------------------------------------------------------------------------------------------
_lock = threading.Lock()
_worker: Worker | None = None
_down_until = 0.0
_local = contextvars.ContextVar("lla_remote_local_only", default=False)


def _down(why: str) -> None:
    global _down_until
    _down_until = time.monotonic() + RETRY_S
    log.info("worker computer unreachable (%s); using this computer's models for %.0f s", why, RETRY_S)


@contextlib.contextmanager
def local_only() -> Iterator[None]:
    """Work done for another computer (as its worker) is never sent on again."""
    tok = _local.set(True)
    try:
        yield
    finally:
        _local.reset(tok)


def _validated(url: str) -> tuple[str, set[str]]:
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.path not in ("", "/"):
        raise ValueError("give the other computer's address as http://<address>:<port>")
    try:
        hosts = lan_addresses(parts.hostname)
    except OSError as e:
        raise ValueError(f"{parts.hostname} was not found on this network") from e
    return f"{parts.scheme}://{parts.netloc}", hosts


def configure(worker: Worker | None) -> None:
    """Use `worker` from now on (None: this computer only)."""
    global _worker, _down_until
    with _lock:
        gateway.lan_hosts.clear()
        if worker is not None:
            _, hosts = _validated(worker.url)
            gateway.lan_hosts.update(hosts)
        _worker, _down_until = worker, 0.0


def load(engine: Any) -> None:
    """At start: the worker saved in prefs."""
    raw = engine.prefs.get(PREF)
    if not raw:
        return
    try:
        configure(Worker(url=raw["url"], token=raw["token"], roles=list(raw.get("roles") or ROLES)))
    except (ValueError, KeyError, OSError) as e:
        log.warning("worker computer not used: %s", e)


def save(engine: Any, worker: Worker | None) -> None:
    if worker is None:
        engine.prefs.delete(PREF)
    else:
        engine.prefs.set(PREF, {"url": worker.url, "token": worker.token, "roles": worker.roles})
    configure(worker)


def pair(url: str, code: str) -> Worker:
    """Pair with a `--worker` engine using the code it shows; returns the worker (not saved yet)."""
    base, hosts = _validated(url)
    gateway.lan_hosts.update(hosts)
    try:
        with gateway.client(base_url=base + "/api/v1", timeout=10) as c:
            r = c.post("/pair", json={"code": code.strip(), "clientName": "Language Learning engine",
                                      "clientKind": "other"})
    except (httpx.TransportError, NetworkUnavailable) as e:
        raise RemoteError(f"Couldn't reach {base}. Is the app open there with sharing on? If it is, its firewall may "
                          "block this computer: see \"can't find this one?\" on that computer.") from e
    if r.status_code == 403:
        raise RemoteError("That code isn't right. Type the 6-digit code shown on the other computer.")
    if r.status_code == 429:
        raise RemoteError("Too many wrong codes: wait a minute, then try again.")
    if r.status_code >= 400:
        try:
            msg = r.json().get("message") or r.text
        except json.JSONDecodeError:
            msg = r.text
        raise RemoteError(f"pairing refused: {msg}")
    return Worker(url=base, token=str(r.json()["token"]))


def current() -> Worker | None:
    return _worker


def for_role(role: str) -> Worker | None:
    """The worker to send `role` work to now, or None (none paired, role not ticked, recently unreachable, or this
    is work being done for another computer)."""
    w = _worker
    if w is None or _local.get() or role not in w.roles or time.monotonic() < _down_until:
        return None
    return w
