"""Translate ahead (runtime.best_quality) uses the strongest installed model that fits fully on the GPU."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.ai import runtime
from app.ai.registry import get_registry


def _install(models: Path, *ids: str) -> None:
    for model_id in ids:
        item = get_registry().get(model_id)
        assert item is not None
        d = item.local_dir(models)
        d.mkdir(parents=True, exist_ok=True)
        for f in item.files:
            (d / f.name).write_bytes(b"x")


def test_stronger_models_only_for_work_nobody_waits_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_FAKE_HW", "low")  # RTX 3050 Laptop, 4 GB
    monkeypatch.setenv("LLA_MODELS_DIR", str(tmp_path))
    monkeypatch.setattr("app.ai.state.selected_models", dict)
    _install(tmp_path, "asr-whisper-large-v3-turbo-int8", "asr-whisper-large-v3-int8", "asr-whisper-large-v3-fp16",
             "mt-hymt2-1.8b-q4", "mt-hymt2-1.8b-q8", "mt-hymt2-7b-q4")
    assert runtime.model_for("asr").id == "asr-whisper-large-v3-turbo-int8"
    assert runtime.model_for("mt").id == "mt-hymt2-1.8b-q4"
    with runtime.best_quality():
        assert runtime.model_for("asr").id == "asr-whisper-large-v3-int8"  # fp16 doesn't fit 3.5 GB
        assert runtime.model_for("mt").id == "mt-hymt2-1.8b-q8"  # the 7B would spill onto the CPU
    assert runtime.model_for("mt").id == "mt-hymt2-1.8b-q4"
