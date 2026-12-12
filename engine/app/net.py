"""Network gateway (PRODUCTION_PLAN §A13.2 rule 1).

Every outbound network call in the engine goes through here. While Offline mode is on the
gateway refuses all of them with `OfflineError`. Jobs that hit `NetworkUnavailable` are
re-queued as "waiting for network" instead of failing (rule 5).
"""

from __future__ import annotations

import ipaddress
import socket
import threading
from collections.abc import Callable
from typing import Any

import httpx


class NetworkUnavailable(RuntimeError):
    """No network (or the network is unreachable). Jobs treat this as 'wait and retry'."""


class OfflineError(NetworkUnavailable):
    """Offline mode is on: outbound network access is refused."""


def is_network_error(exc: BaseException) -> bool:
    """True if `exc` means 'the network is not available right now'."""
    if isinstance(exc, NetworkUnavailable | httpx.TransportError | ConnectionError):
        return True
    return isinstance(exc, socket.gaierror | TimeoutError)


class NetGateway:
    def __init__(self, offline: bool = False) -> None:
        self._offline = offline
        self._lock = threading.Lock()
        self._listeners: list[Callable[[bool], None]] = []

    @property
    def offline(self) -> bool:
        return self._offline

    def set_offline(self, flag: bool) -> bool:
        """Switch Offline mode; returns True if the value changed. Notifies listeners."""
        with self._lock:
            changed = flag != self._offline
            self._offline = flag
            listeners = list(self._listeners)
        if changed:
            for fn in listeners:
                fn(flag)
        return changed

    def add_listener(self, fn: Callable[[bool], None]) -> None:
        self._listeners.append(fn)

    def guard(self, purpose: str = "") -> None:
        """Raise OfflineError if outbound access is not allowed."""
        if self._offline:
            what = f" for {purpose}" if purpose else ""
            raise OfflineError(f"Offline mode is on: network access refused{what}")

    # -- httpx helpers: every request/stream is guarded --------------------------------
    def _hook(self, request: httpx.Request) -> None:
        self.guard(str(request.url.host))

    def client(self, **kwargs: Any) -> httpx.Client:
        hooks = kwargs.pop("event_hooks", {}) or {}
        hooks.setdefault("request", []).insert(0, self._hook)
        return httpx.Client(event_hooks=hooks, **kwargs)

    def async_client(self, **kwargs: Any) -> httpx.AsyncClient:
        async def hook(request: httpx.Request) -> None:
            self.guard(str(request.url.host))

        hooks = kwargs.pop("event_hooks", {}) or {}
        hooks.setdefault("request", []).insert(0, hook)
        return httpx.AsyncClient(event_hooks=hooks, **kwargs)

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        self.guard(url)
        try:
            with self.client() as c:
                return c.request(method, url, **kwargs)
        except httpx.TransportError as exc:
            raise NetworkUnavailable(str(exc)) from exc

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)


gateway = NetGateway()


def get_gateway() -> NetGateway:
    return gateway


_guard_installed = False


def install_socket_guard(gw: NetGateway | None = None) -> None:
    """Best-effort: make every non-loopback `socket.connect` fail while Offline mode is on,
    covering libraries that bypass the gateway (§A13.2 rule 3). Idempotent."""
    global _guard_installed
    if _guard_installed:
        return
    _guard_installed = True
    gw = gw or gateway
    orig_connect = socket.socket.connect
    orig_connect_ex = socket.socket.connect_ex

    def local(addr: Any, family: int) -> bool:
        if family == socket.AF_UNIX:
            return True
        host = addr[0] if isinstance(addr, tuple) and addr else None
        if not isinstance(host, str):
            return False
        if host in ("localhost", ""):
            return True
        try:
            return ipaddress.ip_address(host.split("%")[0]).is_loopback
        except ValueError:
            return False

    def connect(self: socket.socket, addr: Any) -> None:
        if gw.offline and not local(addr, self.family):
            raise OfflineError(f"Offline mode is on: refusing connection to {addr!r}")
        orig_connect(self, addr)

    def connect_ex(self: socket.socket, addr: Any) -> int:
        if gw.offline and not local(addr, self.family):
            raise OfflineError(f"Offline mode is on: refusing connection to {addr!r}")
        return orig_connect_ex(self, addr)

    socket.socket.connect = connect  # type: ignore[method-assign,assignment]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign,assignment]
