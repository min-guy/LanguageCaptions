"""Chrome native messaging host (PRODUCTION_PLAN §A12.1 E6).

Speaks Chrome's native messaging framing on stdin/stdout (4-byte native-endian length + UTF-8
JSON). Requests:

* `{"type":"ping"}`                                   -> `{"ok":true,"type":"pong"}`
* `{"type":"discover"}`                               -> engine info from the discovery file
  (`host`, `port`, `pid`, `engineVersion`, `contractVersion`) or `engine_not_running`
* `{"type":"pair","clientName"?:str}`                 -> reads the pairing code (same OS user) and
  performs `POST /api/v1/pair` itself; returns `{host, port, token, ...}`

Install manifests with `uv run python -m app.native_host install [--ext-id ID]`.
"""

from __future__ import annotations

import json
import os
import struct
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, BinaryIO

from app.store import paths

HOST_NAME = "com.lla.engine"
PLACEHOLDER_EXT_ID = "a" * 32  # replace with the real extension id via --ext-id / LLA_EXTENSION_ID
MAX_IN_BYTES = 1 << 20  # Chrome allows 64 MiB ext->host; we never need more than 1 MiB
MAX_OUT_BYTES = 1 << 20  # Chrome's host->ext limit

BROWSER_DIRS = {
    "brave": ".config/BraveSoftware/Brave-Browser/NativeMessagingHosts",
    "chromium": ".config/chromium/NativeMessagingHosts",
    "chrome": ".config/google-chrome/NativeMessagingHosts",
}
DEFAULT_BROWSERS = ("brave", "chromium")


# -- framing ------------------------------------------------------------------------------
def read_message(stream: BinaryIO) -> dict[str, Any] | None:
    """Read one framed message; None on clean EOF. Raises ValueError on a bad frame."""
    head = stream.read(4)
    if len(head) < 4:
        return None
    (length,) = struct.unpack("=I", head)
    if length > MAX_IN_BYTES:
        raise ValueError(f"message too large ({length} bytes)")
    body = stream.read(length)
    if len(body) < length:
        return None
    msg = json.loads(body.decode("utf-8"))
    if not isinstance(msg, dict):
        raise TypeError("message must be a JSON object")
    return msg


def write_message(stream: BinaryIO, msg: dict[str, Any]) -> None:
    """Write one native-messaging message (length-prefixed JSON)."""
    data = json.dumps(msg, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_OUT_BYTES:
        data = json.dumps({"ok": False, "error": "response_too_large"}).encode("utf-8")
    stream.write(struct.pack("=I", len(data)) + data)
    stream.flush()


# -- request handling -----------------------------------------------------------------------
def _discover(runtime_dir: Path | None) -> dict[str, Any] | None:
    return paths.read_discovery(runtime_dir)


def _read_code(info: dict[str, Any]) -> str | None:
    data_dir = Path(info.get("dataDir") or paths.data_dir())
    try:
        return (data_dir / "pairing_code").read_text().strip()
    except OSError:
        return None


def _public(info: dict[str, Any]) -> dict[str, Any]:
    keys = ("host", "port", "pid", "engineVersion", "contractVersion")
    return {k: info[k] for k in keys if k in info}


def handle(msg: dict[str, Any], runtime_dir: Path | None = None) -> dict[str, Any]:
    """Answer one message from the extension (ping, discover the engine's address…)."""
    kind = msg.get("type")
    if kind == "ping":
        return {"ok": True, "type": "pong"}
    if kind not in ("discover", "pair"):
        return {"ok": False, "error": "unknown_request", "message": f"unknown type {kind!r}"}
    info = _discover(runtime_dir)
    if info is None:
        return {"ok": False, "error": "engine_not_running",
                "message": "Engine is not running (no live discovery file)"}
    if kind == "discover":
        return {"ok": True, "type": "discover", **_public(info)}
    code = _read_code(info)
    if code is None:
        return {"ok": False, "error": "no_pairing_code", "message": "Pairing code file not found"}
    name = msg.get("clientName")
    body = json.dumps(
        {"code": code, "clientKind": "extension",
         "clientName": name if isinstance(name, str) else "extension"}
    ).encode()
    url = f"http://{info.get('host', '127.0.0.1')}:{info['port']}/api/v1/pair"
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:  # loopback only
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": "pair_failed", "message": f"engine answered {exc.code}"}
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": "engine_unreachable", "message": str(exc)}
    return {"ok": True, "type": "pair", **_public(info), "token": data["token"],
            "contractVersion": data.get("contractVersion"),
            "engineVersion": data.get("engineVersion")}


def run(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None,
        runtime_dir: Path | None = None) -> None:
    """Serve requests until the browser closes the pipe."""
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    while True:
        try:
            msg = read_message(stdin)
        except (ValueError, TypeError) as exc:
            write_message(stdout, {"ok": False, "error": "bad_request", "message": str(exc)})
            return  # framing is lost; end the session
        if msg is None:
            return
        reply = handle(msg, runtime_dir)
        if "id" in msg:
            reply["id"] = msg["id"]
        write_message(stdout, reply)


# -- install --------------------------------------------------------------------------------
def launcher_path() -> Path:
    """Path of the native host launcher script."""
    return Path(__file__).resolve().parents[2] / "native-host" / "lla-native-host.sh"


def manifest(ext_ids: list[str], path: Path) -> dict[str, Any]:
    """Native messaging host manifest for the given extension ids."""
    return {
        "name": HOST_NAME,
        "description": "Language Learning engine: discovery and pairing",
        "path": str(path),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{i}/" for i in ext_ids],
    }


def install(
    ext_ids: list[str] | None = None,
    browsers: tuple[str, ...] = DEFAULT_BROWSERS,
    home: Path | None = None,
) -> list[Path]:
    """Install the native host manifest for Chromium-based browsers."""
    ids = ext_ids or [os.environ.get("LLA_EXTENSION_ID", PLACEHOLDER_EXT_ID)]
    launcher = launcher_path()
    if launcher.exists():
        launcher.chmod(launcher.stat().st_mode | 0o111)
    home = home or Path.home()
    written: list[Path] = []
    for b in browsers:
        d = home / BROWSER_DIRS[b]
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{HOST_NAME}.json"
        f.write_text(json.dumps(manifest(ids, launcher), indent=2) + "\n")
        written.append(f)
    return written


def uninstall(browsers: tuple[str, ...] = tuple(BROWSER_DIRS), home: Path | None = None) -> list[Path]:
    """Remove the native host manifests."""
    home = home or Path.home()
    removed: list[Path] = []
    for b in browsers:
        f = home / BROWSER_DIRS[b] / f"{HOST_NAME}.json"
        if f.exists():
            f.unlink()
            removed.append(f)
    return removed
