"""CUDA library preloading is safe whether or not the nvidia wheels / a GPU are present."""

import os

from app.ai import cuda_libs


def test_preload_is_idempotent_and_never_raises() -> None:
    cuda_libs._done = False
    first = cuda_libs.preload()
    assert first >= 0
    assert cuda_libs.preload() == 0  # second call is a no-op
    for d in cuda_libs.lib_dirs():
        assert d.name == ("bin" if os.name == "nt" else "lib") and d.is_dir()
