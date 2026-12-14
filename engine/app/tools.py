"""External programs the engine runs (ffmpeg, llama-server, Java): where they are and how to get them.

The installed Windows app ships all three in `<resources>/bin` (the desktop app puts that folder on PATH and
sets `LLA_BUNDLE_BIN`; Java lives in `bin/jre`, exported as `JAVA_HOME`). From a source checkout or on Linux
they come from the system; `status()` reports what is missing with an install hint for this OS.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from app.contracts import ExternalTool

_EXE = ".exe" if os.name == "nt" else ""

#: id -> (label, needed for, required)
TOOLS: dict[str, tuple[str, str, bool]] = {
    "ffmpeg": ("FFmpeg", "playing and importing videos, audio for transcription", True),
    "llama-server": ("llama.cpp (llama-server)", "Ask and AI word definitions", False),
    "java": ("Java runtime", "the better Vietnamese word splitter (VnCoreNLP)", False),
}

_HINTS: dict[str, dict[str, str]] = {
    "windows": {
        "ffmpeg": "winget install Gyan.FFmpeg",
        "llama-server": "winget install llama.cpp (or set LLA_LLAMA_SERVER to llama-server.exe)",
        "java": "winget install EclipseAdoptium.Temurin.21.JRE",
    },
    "arch": {
        "ffmpeg": "sudo pacman -S ffmpeg",
        "llama-server": "sudo pacman -S llama-cpp ggml-cuda (or set LLA_LLAMA_SERVER)",
        "java": "sudo pacman -S jre-openjdk-headless",
    },
    "debian": {
        "ffmpeg": "sudo apt install ffmpeg",
        "llama-server": "download llama-server from github.com/ggml-org/llama.cpp/releases and set LLA_LLAMA_SERVER",
        "java": "sudo apt install default-jre-headless",
    },
    "mac": {
        "ffmpeg": "brew install ffmpeg",
        "llama-server": "brew install llama.cpp",
        "java": "brew install openjdk",
    },
}


def _os_family() -> str:
    if os.name == "nt":
        return "windows"
    if sys.platform == "darwin":
        return "mac"
    return "arch" if Path("/etc/arch-release").exists() else "debian"


def find_java() -> str | None:
    """`$JAVA_HOME/bin/java`, else `java` on PATH."""
    home = os.environ.get("JAVA_HOME")
    if home and (Path(home) / "bin" / f"java{_EXE}").is_file():
        return str(Path(home) / "bin" / f"java{_EXE}")
    return shutil.which("java")


def find(tool: str) -> str | None:
    """Path of a tool, or None."""
    if tool == "java":
        return find_java()
    if tool == "llama-server":
        from app.ai.llama_server import LlamaServerError, binary

        try:
            return binary()
        except LlamaServerError:
            return None
    return shutil.which(tool)


def _version(tool: str, path: str) -> str | None:
    args = {"java": ["-version"], "llama-server": ["--version"]}.get(tool, ["-version"])
    try:
        r = subprocess.run([path, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in (r.stdout + "\n" + r.stderr).splitlines():
        line = line.strip()
        if line and ("version" in line.lower() or tool == "ffmpeg"):
            return line[:120]
    return None


def _bundled(path: str) -> bool:
    b = os.environ.get("LLA_BUNDLE_BIN")
    if not b:
        return False
    try:
        return Path(path).resolve().is_relative_to(Path(b).resolve())
    except OSError:
        return False


def status() -> list[ExternalTool]:
    """Every external tool: found or not, where, which version, and how to install it if missing."""
    hints = _HINTS[_os_family()]
    out: list[ExternalTool] = []
    for tid, (label, needed, required) in TOOLS.items():
        path = find(tid)
        out.append(ExternalTool(
            id=tid,  # type: ignore[arg-type]
            label=label, neededFor=needed, required=required, found=path is not None,
            path=path, version=_version(tid, path) if path else None,
            bundled=bool(path and _bundled(path)),
            installHint=None if path else hints[tid],
        ))
    return out
