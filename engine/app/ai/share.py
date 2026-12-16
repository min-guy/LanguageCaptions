"""8B, made easy: "Let other computers use this one" (Settings → Home network).

Switched on, this engine also listens on the home network (TCP `PORT`) with `create_share_app`: only the worker
routes, with their own pairing code. It also answers "who is there?" broadcasts on UDP `PORT`, so the other
computer's Settings finds it by itself and the user only types the code shown here. The setting is remembered
(prefs `share_compute`) and the server starts with the engine. `--worker` (no app) does the same from a terminal.
"""

from __future__ import annotations

import json
import logging
import platform
import shutil
import socket
import threading
import time
from typing import Any

log = logging.getLogger(__name__)

PORT = 8765  # TCP (first free of PORT..PORT+PORT_TRIES-1) and UDP discovery
PORT_TRIES = 10
WINDOWS = platform.system() == "Windows"
MAX_SWEEP = 1024  # also probe each address of networks up to this size (some firewalls drop replies to broadcasts)
PREF = "share_compute"
PROBE = b"LLA-DISCOVER-1"


def _private(ip: str) -> bool:
    import ipaddress

    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    return (a.is_private or a.is_link_local) and not a.is_loopback


def local_addresses() -> list[dict[str, str]]:
    """This computer's IPv4 addresses on home networks, with their network (for firewall advice)."""
    import ipaddress

    import psutil

    out = []
    for nic, addrs in psutil.net_if_addrs().items():
        for a in addrs:
            if a.family == socket.AF_INET and _private(a.address) and a.netmask:
                net = ipaddress.ip_network(f"{a.address}/{a.netmask}", strict=False)
                out.append({"interface": nic, "address": a.address, "network": str(net)})
    return out


def computer_name() -> str:
    return platform.node() or "this computer"


def firewall_help(networks: list[str]) -> dict[str, str] | None:
    """What to run (once, as administrator) if a firewall blocks the other computer; None when nothing is known."""
    net = networks[0] if networks else "192.168.0.0/16"
    system = platform.system()
    if system == "Windows":
        return {"kind": "windows", "text": "When Windows asks whether to allow Language Learning (or Python) on private "
                "networks, choose Allow. If you missed it: Windows Security → Firewall & network protection → Allow an "
                "app through firewall → tick Private for it. Also check that your home Wi-Fi is set to Private, not "
                "Public: Settings → Network & internet → your network → Private network."}
    if system == "Linux":
        if shutil.which("ufw"):
            return {"kind": "ufw", "command": f"sudo ufw allow from {net} to any port {PORT}:{PORT + PORT_TRIES - 1}",
                    "text": "If the other computer can't find this one, run this once in a terminal here:"}
        if shutil.which("firewall-cmd"):
            return {"kind": "firewalld",
                    "command": f"sudo firewall-cmd --permanent --add-port={PORT}-{PORT + PORT_TRIES - 1}/tcp "
                               f"--add-port={PORT}/udp && "
                               "sudo firewall-cmd --reload",
                    "text": "If the other computer can't find this one, run this once in a terminal here:"}
    if system == "Darwin":
        return {"kind": "mac", "text": "When macOS asks whether to accept incoming connections, choose Allow."}
    return None


# -- the shared server ---------------------------------------------------------------------------------------
class _Sharing:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.server: Any = None
        self.thread: threading.Thread | None = None
        self.udp: socket.socket | None = None
        self.app: Any = None
        self.port = 0
        self.error: str | None = None
        self.instance = ""  # tells apart one computer seen through two addresses (Wi-Fi and cable)


_s = _Sharing()


def _answer_probes(sock: socket.socket) -> None:
    from app.api.common import ENGINE_VERSION

    while True:
        try:
            data, (ip, port) = sock.recvfrom(256)
        except ConnectionResetError:  # Windows reports an earlier reply that bounced; keep listening
            continue
        except OSError:
            return  # closed
        if data.strip() != PROBE or not _private(ip):
            continue
        reply = json.dumps({"lla": 1, "id": _s.instance, "name": computer_name(), "port": _s.port,
                            "version": ENGINE_VERSION,
                            "gpu": _gpu_name()}).encode()
        try:
            sock.sendto(reply, (ip, port))
        except OSError:
            log.debug("could not answer a discovery probe from %s", ip, exc_info=True)


def _gpu_name() -> str | None:
    try:
        from app.ai.hardware import get_profile

        gpu = get_profile().gpu
        return gpu.name if gpu else None
    except Exception:  # noqa: BLE001  (only a label)
        return None


def _socket(kind: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, kind)
    if not WINDOWS:  # on Windows SO_REUSEADDR lets another program take the same port; not wanted
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    return sock


def start(ctx: Any, port: int = PORT, discovery_port: int | None = PORT) -> None:
    """Listen on the home network (idempotent). TCP takes the first free port from `port` (another program may
    hold 8765); discovery answers on UDP `discovery_port` (None: not at all). Errors are kept in `status()`."""
    import uuid

    import uvicorn

    from app.api.app import create_share_app

    with _s.lock:
        if _s.server is not None:
            return
        _s.error = None
        tcp: socket.socket | None = None
        last: OSError | None = None
        for p in ([port] if port == 0 else range(port, port + PORT_TRIES)):
            sock = _socket(socket.SOCK_STREAM)
            try:
                sock.bind(("0.0.0.0", p))
                tcp = sock
                break
            except OSError as e:
                sock.close()
                last = e
        if tcp is None:
            _s.error = f"no free port from {port} ({last})"
            log.warning("could not share this computer: %s", _s.error)
            return
        udp: socket.socket | None = None
        if discovery_port is not None:
            udp = _socket(socket.SOCK_DGRAM)
            try:
                udp.bind(("0.0.0.0", discovery_port))
            except OSError:
                udp.close()
                udp = None
                log.warning("UDP %s is taken: other computers must type this one's address", discovery_port)
        _s.port = tcp.getsockname()[1]
        _s.instance = uuid.uuid4().hex
        _s.app = create_share_app(ctx)
        _s.server = uvicorn.Server(uvicorn.Config(_s.app, log_level="warning"))
        _s.thread = threading.Thread(target=_s.server.run, kwargs={"sockets": [tcp]}, name="share", daemon=True)
        _s.thread.start()
        _s.udp = udp
        if udp is not None:
            threading.Thread(target=_answer_probes, args=(udp,), name="share-discovery", daemon=True).start()
    log.info("sharing this computer's models on the home network (port %s)", _s.port)


def stop() -> None:
    with _s.lock:
        server, thread, udp = _s.server, _s.thread, _s.udp
        _s.server = _s.thread = _s.udp = _s.app = None
        _s.port = 0
    if udp is not None:
        udp.close()
    if server is not None:
        server.should_exit = True
        if thread is not None:
            thread.join(5)


def running() -> bool:
    return _s.server is not None


def pairing_code() -> str | None:
    app = _s.app
    return str(app.state.engine.auth.code) if app is not None else None


def paired_count() -> int:
    app = _s.app
    if app is None:
        return 0
    try:
        return len(app.state.engine.auth._tokens)
    except AttributeError:
        return 0


def set_on(ctx: Any, on: bool) -> None:
    ctx.prefs.set(PREF, bool(on))
    if on:
        start(ctx)
    else:
        stop()


def load(ctx: Any) -> None:
    if ctx.prefs.get(PREF):
        start(ctx)


def status(ctx: Any) -> dict[str, Any]:
    from app.ai import runtime
    from app.api.routes.worker import ROLES

    addrs = local_addresses()
    models: dict[str, str | None] = {}
    for role in ROLES:
        try:
            models[role] = runtime.model_for(role).id
        except runtime.ModelUnavailable:
            models[role] = None
    return {"on": running(), "wanted": bool(ctx.prefs.get(PREF)), "name": computer_name(), "port": _s.port or PORT,
            "addresses": [a["address"] for a in addrs], "code": pairing_code(), "paired": paired_count(),
            "models": models, "error": _s.error, "firewall": firewall_help([a["network"] for a in addrs])}


# -- finding sharing computers (the other side) --------------------------------------------------------------
def _targets() -> list[str]:
    """Broadcast addresses of this computer's home networks, then every address of the small ones."""
    import ipaddress

    out = ["255.255.255.255"]
    sweep: list[str] = []
    for a in local_addresses():
        net = ipaddress.ip_network(a["network"])
        out.append(str(net.broadcast_address))
        if net.num_addresses <= MAX_SWEEP and len(sweep) < 2 * MAX_SWEEP:
            sweep += [str(h) for h in net.hosts() if str(h) != a["address"]]
    return list(dict.fromkeys(out + sweep))


def discover(timeout: float = 1.5, port: int = PORT, targets: set[str] | None = None) -> list[dict[str, Any]]:
    """Computers on the home network sharing their models: [{name, address, port, gpu, version}], each once."""
    mine = {a["address"] for a in local_addresses()}
    if targets is None:  # everyone at home; else (tests) just these, own computer included
        send = _targets()
    else:
        send, mine = sorted(targets), set()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    ioctl, flag = getattr(sock, "ioctl", None), getattr(socket, "SIO_UDP_CONNRESET", None)
    if ioctl is not None and flag is not None:  # Windows: don't fail on "port unreachable" from silent hosts
        ioctl(flag, False)
    sock.bind(("0.0.0.0", 0))
    found: dict[str, dict[str, Any]] = {}
    try:
        for t in send:
            try:
                sock.sendto(PROBE, (t, port))
            except OSError:
                continue
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            sock.settimeout(left)
            try:
                data, (ip, _) = sock.recvfrom(1024)
            except ConnectionResetError:
                continue
            except (TimeoutError, OSError):
                break
            if not _private(ip) or ip in mine:
                continue
            try:
                info = json.loads(data)
            except ValueError:
                continue
            if not isinstance(info, dict) or info.get("lla") != 1:
                continue
            key = str(info.get("id") or ip)
            if key in found:
                continue  # the same computer answering on another of its addresses
            found[key] = {"name": str(info.get("name") or ip)[:80], "address": ip, "port": int(info.get("port") or port),
                          "gpu": info.get("gpu"), "version": info.get("version")}
    finally:
        sock.close()
    return sorted(found.values(), key=lambda f: str(f["name"]))


def forget_all(ctx: Any) -> None:
    """Computers paired before can no longer use this one (they pair again with the new code)."""
    was_on = running()
    stop()
    from app.store.paths import private_dir

    folder = private_dir(ctx.config.data_dir / "share")
    for name in ("tokens.json", "pairing_code"):
        (folder / name).unlink(missing_ok=True)
    if was_on:
        start(ctx)
