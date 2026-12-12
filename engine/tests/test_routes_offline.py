from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai import hardware
from app.api.common import make_test_client


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("LLA_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("LLA_FAKE_HW", "low")
    monkeypatch.delenv("LLA_OFFLINE", raising=False)
    hardware.reset_cache()
    c, _ = make_test_client(tmp_path)
    with c:
        yield c
    hardware.reset_cache()


def test_offline_status_gaps_and_install(client: TestClient, tmp_path: Path) -> None:
    j = client.get("/api/v1/offline/status").json()
    feats = {f["feature"]: f for f in j["features"]}
    assert j["offlineMode"] is False and j["fullyOffline"] is False
    assert feats["player.local"]["available"] is True
    assert feats["explain.llm"]["available"] is False
    assert feats["explain.llm"]["missingAssets"] == ["llm-qwen3-4b-instruct-q4"]
    # simulate an installed OCR model
    d = tmp_path / "models" / "rapidocr-ppocrv4-ch"
    d.mkdir(parents=True)
    for n in ("ch_PP-OCRv4_det_infer.onnx", "ch_PP-OCRv4_rec_infer.onnx",
              "ch_ppocr_mobile_v2.0_cls_infer.onnx"):
        (d / n).write_bytes(b"x")
    feats = {f["feature"]: f for f in client.get("/api/v1/offline/status").json()["features"]}
    assert feats["ocr.hardsubs"]["available"] is True


def test_download_all_returns_jobs(client: TestClient) -> None:
    client.put("/api/v1/settings", json={"offlineMode": True})  # jobs queue but never fetch
    r = client.post("/api/v1/assets/download-all")
    assert r.status_code == 200
    j = r.json()
    assert len(j["jobIds"]) >= 4 and j["totalSizeGb"] > 1
    assert len(set(j["jobIds"])) == len(j["jobIds"])
