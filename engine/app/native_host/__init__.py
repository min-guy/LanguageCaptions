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
import re
import shlex
import struct
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, BinaryIO

from app.store import paths

HOST_NAME = "com.lla.engine"
PLACEHOLDER_EXT_ID = "a" * 32  # replace with the real extension id via --ext-id / LLA_EXTENSION_ID
# The extension's own id: fixed by the public `key` in apps/extension/wxt.config.ts, so the same on every computer
# and wherever the unpacked folder lives. Always allowed, so setting up the connection needs no id from the user.
EXTENSION_ID = "likjfggeckcdpcncckocadmigfafcjna"
MAX_IN_BYTES = 1 << 20  # Chrome allows 64 MiB ext->host; we never need more than 1 MiB
MAX_OUT_BYTES = 1 << 20  # Chrome's host->ext limit

BROWSER_DIRS = {
    "brave": ".config/BraveSoftware/Brave-Browser/NativeMessagingHosts",
    "chromium": ".config/chromium/NativeMessagingHosts",
    "chrome": ".config/google-chrome/NativeMessagingHosts",
    "edge": ".config/microsoft-edge/NativeMessagingHosts",
}
DEFAULT_BROWSERS = ("brave", "chromium")
EXT_ID_RE = re.compile(r"^[a-p]{32}$")  # Chrome extension ids: 32 letters a-p
# Windows: Chrome-family browsers find hosts through registry keys (HKCU) pointing at the manifest file.
WINDOWS_REG_KEYS = {
    "brave": r"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts",
    "chromium": r"Software\Chromium\NativeMessagingHosts",
    "chrome": r"Software\Google\Chrome\NativeMessagingHosts",
    "edge": r"Software\Microsoft\Edge\NativeMessagingHosts",
}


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
        return (data_dir / "pairing_code").read_text(encoding="utf-8").strip()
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
    """Path of the repo's native host launcher script (dev checkouts; `install` writes its own launcher)."""
    return Path(__file__).resolve().parents[2] / "native-host" / "lla-native-host.sh"


def posix_launcher(directory: Path) -> Path:
    """Write `lla-native-host.sh` that runs this Python with the engine package importable.

    Lives in the data dir, not the engine folder: an installed app's engine source sits in a path that
    can change (an AppImage mounts it anew on every start) and does not ship the repo launcher. The
    data/runtime dir overrides of the process that installs it are kept, so the host finds the same engine.
    """
    engine_dir = Path(__file__).resolve().parents[2]
    directory.mkdir(parents=True, exist_ok=True)
    keep = "".join(
        f"export {k}={shlex.quote(os.environ[k])}\n" for k in ("LLA_DATA_DIR", "LLA_RUNTIME_DIR") if os.environ.get(k)
    )
    f = directory / "lla-native-host.sh"
    f.write_text(
        "#!/bin/sh\n"
        "# Written by `python -m app.native_host install`; the browser starts it with a minimal environment.\n"
        f"{keep}"
        f"export PYTHONPATH={shlex.quote(str(engine_dir))}${{PYTHONPATH:+:$PYTHONPATH}}\n"
        f"exec {shlex.quote(sys.executable)} -m app.native_host run\n",
        encoding="utf-8",
    )
    f.chmod(0o755)
    return f


def detected_browsers(home: Path | None = None) -> tuple[str, ...]:
    """Browsers whose config folder exists (Linux/macOS layout), else the defaults."""
    home = home or Path.home()
    found = tuple(b for b, d in BROWSER_DIRS.items() if (home / d).parent.is_dir())
    return found or DEFAULT_BROWSERS


# Executable names of the Chromium-family browsers (first argument of their main process).
BROWSER_EXES = {
    "brave": ("brave", "brave-browser"),
    "chromium": ("chromium", "chromium-browser"),
    "chrome": ("chrome", "google-chrome", "google-chrome-stable"),
    "edge": ("msedge", "microsoft-edge", "microsoft-edge-stable"),
}
Profile = tuple[str, Path]  # (browser, --user-data-dir)


def running_profiles(proc: Path = Path("/proc")) -> list[Profile]:
    """Browsers running with `--user-data-dir` (Linux). Such a browser reads native host manifests only from
    `<user-data-dir>/NativeMessagingHosts`, not from its usual config folder."""
    found: dict[Path, str] = {}
    try:
        entries = list(proc.iterdir())
    except OSError:
        return []
    for e in entries:
        if not e.name.isdigit():
            continue
        try:
            # Chromium rewrites its argv as one space-joined string, so parse the joined command line.
            cmd = " ".join(x for x in (e / "cmdline").read_bytes().decode("utf-8", "replace").split("\0") if x)
        except OSError:
            continue
        try:
            exe = Path(os.readlink(e / "exe")).name
        except OSError:
            exe = Path(cmd.split(" --", 1)[0]).name
        browser = next((b for b, names in BROWSER_EXES.items() if exe in names), None)
        if browser is None or " --type=" in cmd:  # child processes repeat the flags
            continue
        m = re.search(r"--user-data-dir[= ](.+?)(?= --|$)", cmd)
        if m:
            found.setdefault(Path(m.group(1).strip().strip('"')).expanduser().resolve(), browser)
    return [(b, d) for d, b in found.items()]


def _profiles_file(store_dir: Path | None) -> Path:
    return (store_dir or paths.data_dir() / "native-host") / "profiles.json"


def remembered_profiles(store_dir: Path | None = None) -> list[Profile]:
    """Custom profile folders the host was installed into (kept so status still lists them while closed)."""
    try:
        raw = json.loads(_profiles_file(store_dir).read_text(encoding="utf-8"))
        return [(str(x["browser"]), Path(x["dir"])) for x in raw]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _remember_profiles(profiles: list[Profile], store_dir: Path | None) -> None:
    merged = {d: b for b, d in [*remembered_profiles(store_dir), *profiles]}
    f = _profiles_file(store_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps([{"browser": b, "dir": str(d)} for d, b in merged.items()], indent=2) + "\n", encoding="utf-8")


def profile_manifest(profile_dir: Path) -> Path:
    return profile_dir / "NativeMessagingHosts" / f"{HOST_NAME}.json"


def check_ext_ids(ids: list[str]) -> list[str]:
    """Normalise extension ids; ValueError for anything that is not a Chrome extension id."""
    out = [i.strip().lower() for i in ids]
    bad = [i for i in out if not EXT_ID_RE.match(i)]
    if bad:
        raise ValueError(f"not an extension id (32 letters a-p): {', '.join(bad)}")
    return out


def _manifest_info(browser: str, f: Path, profile: Path | None) -> dict[str, Any] | None:
    try:
        m = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ids = [str(o).removeprefix("chrome-extension://").rstrip("/") for o in m.get("allowed_origins", [])]
    launcher = m.get("path")
    return {"browser": browser, "manifest": str(f), "launcher": launcher,
            "launcherExists": bool(launcher) and Path(str(launcher)).exists(), "extensionIds": ids,
            **({"profile": str(profile)} if profile else {})}


def status(home: Path | None = None, profiles: list[Profile] | None = None,
           store_dir: Path | None = None) -> list[dict[str, Any]]:
    """Installed manifests: `[{browser, manifest, extensionIds, profile?}]` (Windows: via the registry keys).
    Also custom profile folders: those given, remembered from earlier installs and (default) running ones."""
    out = _status_default(home)
    if os.name != "nt":
        extra = [*remembered_profiles(store_dir), *(running_profiles() if profiles is None and home is None else profiles or [])]
        seen: set[Path] = set()
        for b, d in extra:
            if d in seen:
                continue
            seen.add(d)
            info = _manifest_info(b, profile_manifest(d), d)
            if info:
                out.append(info)
    return out


def _status_default(home: Path | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for b, rel in BROWSER_DIRS.items():
        f: Path | None = home / rel / f"{HOST_NAME}.json" if home else None
        if os.name == "nt" and home is None:
            import winreg  # type: ignore[import-not-found,unused-ignore]

            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{WINDOWS_REG_KEYS[b]}\\{HOST_NAME}") as k:  # type: ignore[attr-defined,unused-ignore]
                    f = Path(winreg.QueryValue(k, None))  # type: ignore[attr-defined,unused-ignore]
            except OSError:
                continue
        elif f is None:
            f = Path.home() / rel / f"{HOST_NAME}.json"
        info = _manifest_info(b, f, None)
        if info:
            out.append(info)
    return out


def manifest(ext_ids: list[str], path: Path) -> dict[str, Any]:
    """Native messaging host manifest for the given extension ids."""
    return {
        "name": HOST_NAME,
        "description": "Language Learning engine: discovery and pairing",
        "path": str(path),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{i}/" for i in ext_ids],
    }


def windows_launcher(directory: Path) -> Path:
    """Write a `.cmd` launcher that runs this Python with the engine package importable (Windows)."""
    engine_dir = Path(__file__).resolve().parents[2]
    directory.mkdir(parents=True, exist_ok=True)
    f = directory / "lla-native-host.cmd"
    f.write_text(
        "@echo off\r\n"
        f'set "PYTHONPATH={engine_dir}"\r\n'
        f'"{sys.executable}" -m app.native_host run\r\n',
        encoding="utf-8",
    )
    return f


def install_windows(ext_ids: list[str], browsers: tuple[str, ...], directory: Path | None = None) -> list[Path]:
    """Windows: manifest + launcher in `<data>/native-host`, registered under HKCU for each browser."""
    import winreg  # type: ignore[import-not-found,unused-ignore]

    d = directory or paths.data_dir() / "native-host"
    f = d / f"{HOST_NAME}.json"
    f.write_text(json.dumps(manifest(ext_ids, windows_launcher(d)), indent=2) + "\n", encoding="utf-8")
    for b in browsers:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{WINDOWS_REG_KEYS[b]}\\{HOST_NAME}") as k:  # type: ignore[attr-defined,unused-ignore]
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(f))  # type: ignore[attr-defined,unused-ignore]
    return [f]


def uninstall_windows(browsers: tuple[str, ...]) -> list[Path]:
    """Windows: remove the registry keys (the manifest file in the data dir is left)."""
    import contextlib
    import winreg  # type: ignore[import-not-found,unused-ignore]

    for b in browsers:
        with contextlib.suppress(OSError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f"{WINDOWS_REG_KEYS[b]}\\{HOST_NAME}")  # type: ignore[attr-defined,unused-ignore]
    return []


def install(
    ext_ids: list[str] | None = None,
    browsers: tuple[str, ...] = DEFAULT_BROWSERS,
    home: Path | None = None,
    launcher_dir: Path | None = None,
    profiles: list[Profile] | None = None,
) -> list[Path]:
    """Install the native host manifest for Chromium-based browsers, and into `<dir>/NativeMessagingHosts` of
    each custom profile folder given (`--user-data-dir` browsers; remembered for `status`)."""
    extra = ext_ids or ([os.environ["LLA_EXTENSION_ID"]] if os.environ.get("LLA_EXTENSION_ID") else [])
    ids = check_ext_ids(list(dict.fromkeys([EXTENSION_ID, *(x for x in extra if x != PLACEHOLDER_EXT_ID)])))
    if os.name == "nt" and home is None:
        return install_windows(ids, browsers)
    launcher = posix_launcher(launcher_dir or paths.data_dir() / "native-host")
    home = home or Path.home()
    written: list[Path] = []
    for b in browsers:
        d = home / BROWSER_DIRS[b]
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{HOST_NAME}.json"
        f.write_text(json.dumps(manifest(ids, launcher), indent=2) + "\n", encoding="utf-8")
        written.append(f)
    for _, d in profiles or []:
        f = profile_manifest(d)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(manifest(ids, launcher), indent=2) + "\n", encoding="utf-8")
        written.append(f)
    if profiles:
        _remember_profiles(profiles, launcher_dir)
    return written


def uninstall(browsers: tuple[str, ...] = tuple(BROWSER_DIRS), home: Path | None = None) -> list[Path]:
    """Remove the native host manifests."""
    if os.name == "nt" and home is None:
        return uninstall_windows(browsers)
    home = home or Path.home()
    removed: list[Path] = []
    for b in browsers:
        f = home / BROWSER_DIRS[b] / f"{HOST_NAME}.json"
        if f.exists():
            f.unlink()
            removed.append(f)
    for _, d in remembered_profiles():
        f = profile_manifest(d)
        if f.exists():
            f.unlink()
            removed.append(f)
    return removed
