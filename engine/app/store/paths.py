"""Filesystem locations and the engine discovery file (PRODUCTION_PLAN §A12.6 C3)."""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path
from typing import Any

APP_DIR_NAME = "lla"


IS_WINDOWS = os.name == "nt"


def user_data_base() -> Path:
    """Per-user data root: `%LOCALAPPDATA%` on Windows, `$XDG_DATA_HOME` (`~/.local/share`) elsewhere."""
    if IS_WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def data_dir() -> Path:
    """User data dir (`$LLA_DATA_DIR`, else `<user data root>/lla`)."""
    env = os.environ.get("LLA_DATA_DIR")
    if env:
        return Path(env)
    return user_data_base() / APP_DIR_NAME


def asset_dir() -> Path:
    """Downloaded language assets (`$LLA_ASSET_DIR`, else `<user data root>/lla/assets`, shared by all data dirs)."""
    env = os.environ.get("LLA_ASSET_DIR")
    return Path(env).expanduser() if env else user_data_base() / APP_DIR_NAME / "assets"


LEGACY_DATA_DIR_NAME = "language-learning-app"  # models/dict.db lived here before everything moved under "lla"


def migrate_legacy_data_dir() -> None:
    """One-time move of `$XDG_DATA_HOME/language-learning-app/*` into the app data dir (skips names that exist)."""
    if os.environ.get("LLA_DATA_DIR"):
        return
    old = user_data_base() / LEGACY_DATA_DIR_NAME
    if not old.is_dir():
        return
    new = data_dir()
    new.mkdir(parents=True, exist_ok=True)
    for item in old.iterdir():
        if not (new / item.name).exists():
            item.rename(new / item.name)
    with contextlib.suppress(OSError):
        old.rmdir()  # only if now empty


def runtime_dir() -> Path:
    """Runtime dir holding engine.json (`$LLA_RUNTIME_DIR`, `$XDG_RUNTIME_DIR/lla`, Windows: `<data>/run`)."""
    env = os.environ.get("LLA_RUNTIME_DIR")
    if env:
        return Path(env)
    if IS_WINDOWS:  # no XDG runtime dir; the data dir is already per-user
        return data_dir() / "run"
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base:
        return Path(base) / APP_DIR_NAME
    return Path(f"/tmp/{APP_DIR_NAME}-{os.getuid()}")


def private_dir(path: Path) -> Path:
    """Create a folder only the user can read."""
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        path.chmod(0o700)
    return path


def write_private(path: Path, text: str) -> None:
    """Atomically write a 0600 file."""
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def discovery_path(directory: Path | None = None) -> Path:
    """Path of the engine discovery file (address + pid for clients)."""
    return (directory or runtime_dir()) / "engine.json"


def write_discovery(
    port: int,
    *,
    host: str = "127.0.0.1",
    engine_version: str = "0.0.0",
    contract_version: int = 2,
    data_directory: Path | None = None,
    directory: Path | None = None,
) -> Path:
    """Write `engine.json` (host, port, pid, ...). Never contains secrets."""
    d = private_dir(directory or runtime_dir())
    info: dict[str, Any] = {
        "host": host,
        "port": port,
        "pid": os.getpid(),
        "engineVersion": engine_version,
        "contractVersion": contract_version,
        "startedAt": time.time(),
        "dataDir": str(data_directory or data_dir()),
    }
    path = d / "engine.json"
    write_private(path, json.dumps(info))
    return path


def remove_discovery(directory: Path | None = None) -> None:
    """Delete the discovery file."""
    path = discovery_path(directory)
    with contextlib.suppress(OSError, ValueError, KeyError):
        if json.loads(path.read_text(encoding="utf-8")).get("pid") == os.getpid():
            path.unlink()


def pid_alive(pid: int) -> bool:
    """Whether a process id is alive."""
    if IS_WINDOWS:  # os.kill(pid, 0) would terminate the process on Windows
        import psutil

        return bool(psutil.pid_exists(pid))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_discovery(directory: Path | None = None) -> dict[str, Any] | None:
    """Return engine.json contents if present and the pid is alive, else None."""
    try:
        info = json.loads(discovery_path(directory).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(info, dict) or not isinstance(info.get("port"), int):
        return None
    pid = info.get("pid")
    if isinstance(pid, int) and not pid_alive(pid):
        return None
    return info
