import json
import os
from pathlib import Path

import pytest

from app.ai import hardware
from app.ai.availability import (
    base_availability,
    choose_defaults,
    default_models,
    estimate_availability,
)
from app.ai.registry import get_registry, load_registry
from app.contracts import HardwareProfile


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLA_FAKE_HW", raising=False)
    hardware.reset_cache()


def _avail(hw_name: str) -> dict[str, tuple[str, str | None]]:
    hw = hardware.fake_profile(hw_name)
    reg = get_registry()
    defaults = choose_defaults(hw, reg)
    return {
        i.id: (a.status, a.reason)
        for i in reg.items.values()
        for a in [estimate_availability(i.entry, hw, installed=True, defaults=defaults)]
    }


def test_classify_boundaries() -> None:
    c = hardware.classify_profile
    assert c(None, False) == "cpu_only"
    assert c(8.0, False) == "cpu_only"
    assert c(2.0, True) == "cpu_only"
    assert c(3.0, True) == "low" and c(4.0, True) == "low"
    assert c(5.9, True) == "mid" and c(10.0, True) == "mid"
    assert c(11.0, True) == "high" and c(20.0, True) == "high"
    assert c(24.0, True) == "ultra"


def test_registry_loads_clean() -> None:
    assert not load_registry(fragments=False).errors
    reg = load_registry()
    kinds = {i.entry.kind for i in reg.items.values()}
    assert {"asr", "mt", "llm", "ocr"} <= kinds
    for prof in hardware.PROFILES:
        for mid in default_models(prof).values():
            assert mid in reg.items, mid


def test_fake_env_and_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LLA_FAKE_HW", "ultra")
    assert hardware.probe().profile == "ultra"
    p = tmp_path / "hw.json"
    p.write_text(json.dumps({"base": "low", "gpu": {"vramTotalGb": 12}, "ramTotalGb": 24}))
    monkeypatch.setenv("LLA_FAKE_HW", str(p))
    hw = hardware.probe()
    assert hw.profile == "high" and hw.ramBudgetGb == 18
    monkeypatch.setenv("LLA_FAKE_HW", '{"base": "cpu_only"}')
    assert hardware.probe().gpu is None


def test_real_probe_does_not_crash() -> None:
    hw = hardware.probe_real()
    assert hw.cpuCores >= 1 and hw.ramBudgetGb == max(0, round(hw.ramTotalGb - 6, 2))
    assert hw.diskFreeGb > 0


@pytest.mark.skipif(not os.path.exists("/usr/bin/nvidia-smi") or bool(os.environ.get("LLA_FAKE_HW")),
                    reason="needs the dev RTX 3050 machine")
def test_this_machine_is_low() -> None:
    hw = hardware.probe_real()
    if not hw.gpu or abs(hw.gpu.vramTotalGb - 4.0) > 0.3:
        pytest.skip("not the 4 GB dev GPU")
    assert hw.profile == "low"
    reg = get_registry()
    av = _avail_for(hw)
    assert av["llm-qwen3-4b-instruct-q4"][0] == "recommended"
    assert av["llm-qwen3-8b-q4"][0] == "slower"
    assert av["llm-qwen3-14b-q4"][0] == "slower"
    assert av["llm-qwen3-32b-q4"][0] == "unavailable"
    assert av["asr-whisper-large-v3-fp16"][0] == "unavailable"
    assert reg.get("asr-whisper-large-v3-int8")
    assert av["asr-whisper-large-v3-int8"][0] != "unavailable"


def _avail_for(hw: HardwareProfile) -> dict[str, tuple[str]]:
    reg = get_registry()
    d = choose_defaults(hw, reg)
    return {i.id: (estimate_availability(i.entry, hw, installed=True, defaults=d).status,)
            for i in reg.items.values()}


def test_low_simulated_matches_plan() -> None:
    a = _avail("low")
    assert a["asr-whisper-large-v3-turbo-int8"][0] == "recommended"
    assert a["mt-hymt2-1.8b-q4"][0] == "recommended"  # translates line by line with context
    assert a["mt-hymt2-7b-q8"][0] == "slower"  # bigger hardware: runs here with CPU offload
    assert a["llm-qwen3-4b-instruct-q4"][0] == "recommended"
    assert a["llm-gemma3-4b-q4"][0] == "full_gpu"
    for m in ("llm-qwen3-8b-q4", "llm-gemma3-12b-q4", "llm-qwen3-14b-q4"):
        assert a[m][0] == "slower"
    for m in ("llm-gemma3-27b-q4", "llm-qwen3-32b-q4"):
        st, reason = a[m]
        assert st == "unavailable" and reason and "VRAM" in reason and "RAM" in reason
    assert a["asr-whisper-large-v3-fp16"][0] == "unavailable"
    assert a["asr-whisper-large-v3-int8"][0] == "full_gpu"


def test_cpu_only() -> None:
    a = _avail("cpu_only")
    assert a["asr-whisper-small-int8"][0] == "recommended"
    assert a["llm-qwen3-1.7b-q4"][0] == "recommended"
    assert a["asr-whisper-large-v3-fp16"][0] == "unavailable"
    assert "CUDA" in (a["asr-whisper-large-v3-fp16"][1] or "")
    assert a["llm-qwen3-4b-instruct-q4"][0] == "slower"
    assert a["asr-whisper-large-v3-int8"][0] == "slower"
    assert a["llm-qwen3-32b-q4"][0] == "unavailable"  # 19 GB > 10 GB RAM budget


def test_mid_high_ultra() -> None:
    mid = _avail("mid")
    assert mid["llm-qwen3-8b-q4"][0] == "recommended"
    assert mid["asr-whisper-large-v3-int8"][0] == "recommended"
    assert mid["llm-qwen3-14b-q4"][0] == "slower"
    high = _avail("high")
    assert high["asr-whisper-large-v3-fp16"][0] == "recommended"
    assert high["mt-hymt2-7b-q8"][0] == "recommended"
    assert high["llm-qwen3-14b-q4"][0] == "recommended"
    assert high["llm-qwen3-32b-q4"][0] == "slower"
    ultra = _avail("ultra")
    assert ultra["llm-qwen3-32b-q4"][0] == "recommended"
    assert ultra["llm-gemma3-27b-q4"][0] == "full_gpu"


def test_disk_too_small() -> None:
    hw = hardware.fake_profile('{"base": "high", "diskFreeGb": 1}')
    item = get_registry().get("llm-qwen3-14b-q4")
    assert item
    assert base_availability(item.entry, hw, installed=False).status == "unavailable"
    assert base_availability(item.entry, hw, installed=True).status != "unavailable"


def test_swap_ignored_and_budget() -> None:
    assert hardware.ram_budget_gb(16) == 10
    assert hardware.ram_budget_gb(4) == 0
