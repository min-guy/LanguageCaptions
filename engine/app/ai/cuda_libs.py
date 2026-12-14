"""Make NVIDIA's pip-installed CUDA libraries (cuBLAS, cuDNN) visible to ctranslate2 / faster-whisper.

ctranslate2 dlopens `libcublas.so.12` and `libcudnn*.so.9` by name; the `nvidia-*-cu12` wheels put them under
`site-packages/nvidia/<pkg>/lib`, which is not on the loader path. Loading them once with RTLD_GLOBAL makes
later lookups by soname succeed. No-op when the wheels are absent (a system CUDA install then applies, or the
backends fall back to the CPU, see app.ai.backend).
"""

from __future__ import annotations

import ctypes
import logging
import os
from pathlib import Path

log = logging.getLogger("lla.ai")
_PACKAGES = ("cuda_nvrtc", "cublas", "cudnn")  # dependency order
_done = False


def lib_dirs() -> list[Path]:
    """`site-packages/nvidia/<pkg>/lib` folders that exist."""
    try:
        import nvidia  # namespace package from the nvidia-*-cu12 wheels
    except ImportError:
        return []
    roots = [Path(p) for p in getattr(nvidia, "__path__", [])]
    sub = "bin" if os.name == "nt" else "lib"  # the Windows wheels ship DLLs in bin/
    return [root / pkg / sub for pkg in _PACKAGES for root in roots if (root / pkg / sub).is_dir()]


def preload() -> int:
    """Load every CUDA library from the wheels (idempotent). Returns how many loaded."""
    global _done
    if _done:
        return 0
    _done = True
    if os.name == "nt":  # Windows: add the DLL folders to the search path; ctranslate2 loads them itself
        for d in lib_dirs():
            os.add_dll_directory(str(d))  # type: ignore[attr-defined,unused-ignore]
            os.environ["PATH"] = f"{d}{os.pathsep}{os.environ.get('PATH', '')}"
        return len(lib_dirs())
    pending = [so for d in lib_dirs() for so in sorted(d.glob("lib*.so*"))]
    loaded = 0
    for _ in range(3):  # a few passes settle inter-library dependencies
        failed = []
        for so in pending:
            try:
                ctypes.CDLL(str(so), mode=ctypes.RTLD_GLOBAL)
                loaded += 1
            except OSError:
                failed.append(so)
        if not failed or len(failed) == len(pending):
            pending = failed
            break
        pending = failed
    if pending:
        log.debug("CUDA libs not loaded: %s", [p.name for p in pending])
    return loaded
