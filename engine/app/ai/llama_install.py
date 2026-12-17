"""Install llama.cpp's `llama-server` without the user doing anything.

The translation and chat models run in llama-server (app/ai/llama_server.py). Nothing installed it: a user with a
downloaded Hy-MT2 model got "llama-server is not installed (… `sudo pacman -S llama-cpp ggml-cuda` …)" the first
time they made subtitles (2026-12-16). Now the engine fetches llama.cpp's own prebuilt release for this computer
into `<models>/runtime/llama.cpp/<build>/` when a llama.cpp model is downloaded, on start-up when one is already
there, and as a last resort just before the server is needed. Nothing is installed system-wide; no admin rights.

* The release build is pinned below with the sha256 GitHub publishes for every file; a download that doesn't
  match is refused (app.ai.downloader verifies it).
* Builds, in order of preference: Vulkan (uses NVIDIA, AMD and Intel GPUs alike, small, needs only the graphics
  driver; on a computer without a GPU it runs on the CPU), then the plain CPU build. macOS: the Metal build.
  The CUDA builds are not used: they need a separate 500 MB+ CUDA runtime.
* After unpacking, `llama-server --version` must run; if the Vulkan build can't start (no Vulkan loader), the CPU
  build is installed instead.
* A llama-server the user installed themselves (LLA_LLAMA_SERVER, or on PATH) is always preferred.
"""

from __future__ import annotations

import ctypes.util
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from .paths import models_dir

log = logging.getLogger(__name__)

BUILD = "b13392"
BASE_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/"
# (os, arch) -> [(flavor, file, sha256)] in order of preference. Digests: GitHub's release API (`assets[].digest`).
ASSETS: dict[tuple[str, str], list[tuple[str, str, str]]] = {
    ("linux", "x86_64"): [
        ("vulkan", f"llama-{BUILD}-bin-ubuntu-vulkan-x64.tar.gz", "57865ef28ad3d7c1d4f4900b37a79a84db5f220e8c8c430c1b3ac10db25d13b1"),
        ("cpu", f"llama-{BUILD}-bin-ubuntu-x64.tar.gz", "ca85d38fdf014d07dca7c949583e4e54a9ce20752608dd321ade2995970cbfdd"),
    ],
    ("linux", "arm64"): [
        ("vulkan", f"llama-{BUILD}-bin-ubuntu-vulkan-arm64.tar.gz", "5c4d4dccfac62013e555b6cee080f4be145a53ec1abc79ca273dee12a1c10b88"),
        ("cpu", f"llama-{BUILD}-bin-ubuntu-arm64.tar.gz", "2ed04159a34849731165b19dab6c35c4709661d9d2f4c2dfbfb36f4784c926f3"),
    ],
    ("windows", "x86_64"): [
        ("vulkan", f"llama-{BUILD}-bin-win-vulkan-x64.zip", "7483e622251cf26bf927ef87e7a1a49a2a339fe162d18abe84588a61e802020d"),
        ("cpu", f"llama-{BUILD}-bin-win-cpu-x64.zip", "3305199a4e2e9749b1a1485c9758eef57e0514402768d00f58f82759cd4ad08f"),
    ],
    ("windows", "arm64"): [
        ("vulkan", f"llama-{BUILD}-bin-win-vulkan-arm64.zip", "f13a018a52ca981a629ebdbb986fa5df0363a2ced9450f2b626c263bfad34018"),
        ("cpu", f"llama-{BUILD}-bin-win-cpu-arm64.zip", "decd741c2d01a469fb98a1183688b44d6b9bd266e86488b0e5bad2beae6c7a13"),
    ],
    ("darwin", "arm64"): [
        ("metal", f"llama-{BUILD}-bin-macos-arm64.tar.gz", "fc75ff58949759e0c2f2a157b84ff4f283ee7f258bfa749c22ca5b23de50bff0"),
    ],
}
MARKER = "installed.json"
EXE = "llama-server.exe" if os.name == "nt" else "llama-server"

Progress = Callable[[float, str], object]
_lock = threading.Lock()


class InstallError(RuntimeError):
    """No llama.cpp build for this computer, or none of them could be installed."""


def platform_key() -> tuple[str, str]:
    osname = {"linux": "linux", "win32": "windows", "darwin": "darwin"}.get(sys.platform, sys.platform)
    machine = platform.machine().lower()
    arch = {"amd64": "x86_64", "x64": "x86_64", "aarch64": "arm64"}.get(machine, machine)
    return osname, arch


def has_vulkan() -> bool:
    """Whether a Vulkan loader is installed (it comes with the graphics driver on Windows and most Linux desktops)."""
    if os.name == "nt":
        return (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "vulkan-1.dll").is_file()
    return ctypes.util.find_library("vulkan") is not None


def candidates() -> list[tuple[str, str, str]]:
    """Builds to try on this computer, best first."""
    opts = ASSETS.get(platform_key(), [])
    if not has_vulkan():
        opts = [o for o in opts if o[0] != "vulkan"]
    return opts


def install_dir() -> Path:
    return models_dir() / "runtime" / "llama.cpp" / BUILD


def installed_binary() -> Path | None:
    """The llama-server this module installed, if it is there."""
    try:
        info = json.loads((install_dir() / MARKER).read_text(encoding="utf-8"))
        exe = install_dir() / str(info["binary"])
    except (OSError, ValueError, KeyError):
        return None
    return exe if exe.is_file() else None


def user_binary() -> str | None:
    """A llama-server the user installed (LLA_LLAMA_SERVER, or on PATH)."""
    for cand in (os.environ.get("LLA_LLAMA_SERVER"), "llama-server", "llama.cpp-server"):
        if cand and (shutil.which(cand) or Path(cand).is_file()):
            return shutil.which(cand) or cand
    return None


def needed() -> bool:
    return user_binary() is None and installed_binary() is None


def _find_exe(root: Path) -> Path | None:
    hits = sorted(root.rglob(EXE), key=lambda p: len(p.parts))
    return hits[0] if hits else None


def _runs(exe: Path) -> tuple[bool, str]:
    """Whether the unpacked server starts at all (`--version`)."""
    try:
        r = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=60, check=False,
                           encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return r.returncode == 0, (r.stderr or r.stdout)[-300:]


def install(progress: Progress | None = None, cancel: threading.Event | None = None) -> Path:
    """Install llama-server for this computer (once) and return its path."""
    from . import downloader
    from .registry import extract_archive

    say = progress or (lambda f, m: None)
    with _lock:
        have = installed_binary()
        if have:
            return have
        opts = candidates()
        if not opts:
            raise InstallError(f"llama.cpp has no prebuilt llama-server for {'/'.join(platform_key())}; "
                               "install it yourself and set LLA_LLAMA_SERVER to its path")
        final = install_dir()
        errors: list[str] = []
        for flavor, name, sha in opts:
            work = final.parent / f".{BUILD}-{flavor}.tmp"
            archive = final.parent / name
            shutil.rmtree(work, ignore_errors=True)
            try:
                say(0.05, f"Downloading the translation runtime (llama.cpp, {flavor})")

                def cb(done: int, total: int | None, flavor: str = flavor) -> None:
                    if total:
                        say(0.05 + 0.75 * done / total, f"Downloading the translation runtime (llama.cpp, {flavor})")
                downloader.download_file(BASE_URL + name, archive, sha256=sha, progress=cb, cancel=cancel)
                say(0.85, "Unpacking the translation runtime")
                extract_archive(archive, work, "zip" if name.endswith(".zip") else "tar.gz")
                exe = _find_exe(work)
                if exe is None:
                    raise InstallError(f"{name} has no {EXE}")
                if os.name != "nt":
                    exe.chmod(exe.stat().st_mode | 0o755)
                say(0.95, "Checking the translation runtime")
                ok, out = _runs(exe)
                if not ok:
                    raise InstallError(f"the {flavor} build doesn't start here: {out.strip() or 'no output'}")
                shutil.rmtree(final, ignore_errors=True)
                work.rename(final)
                rel = exe.relative_to(work)
                (final / MARKER).write_text(json.dumps({"binary": str(rel), "flavor": flavor, "build": BUILD,
                                                        "file": name}), encoding="utf-8")
                log.info("installed llama-server %s (%s) in %s", BUILD, flavor, final)
                say(1.0, "Translation runtime installed")
                return final / rel
            except downloader.Cancelled:
                raise
            except Exception as e:
                log.warning("llama-server %s build failed: %s", flavor, e)
                errors.append(f"{flavor}: {e}")
                shutil.rmtree(work, ignore_errors=True)
                if isinstance(e, downloader.OfflineError):
                    raise
            finally:
                archive.unlink(missing_ok=True)
        raise InstallError("couldn't install llama-server: " + "; ".join(errors))


def llamacpp_models_installed() -> bool:
    """Whether any downloaded model runs in llama-server."""
    from .registry import get_registry

    try:
        return any(i.entry.backend == "llamacpp" and i.is_installed() for i in get_registry().items.values())
    except Exception:  # noqa: BLE001
        return False
