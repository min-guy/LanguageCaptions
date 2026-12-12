from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.ai import hardware
from app.api.common import make_test_client


@pytest.fixture
def client(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("LLA_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("LLA_OFFLINE", raising=False)
    hardware.reset_cache()
    c, _ = make_test_client(tmp_path)
    with c:
        yield c
    hardware.reset_cache()


def test_hardware_fake(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_FAKE_HW", "high")
    r = client.get("/api/v1/hardware")
    assert r.status_code == 200 and r.json()["profile"] == "high"
    monkeypatch.setenv("LLA_FAKE_HW", "cpu_only")
    assert client.get("/api/v1/hardware?refresh=true").json()["profile"] == "cpu_only"


def test_hardware_real_and_auth(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLA_FAKE_HW", raising=False)
    j = client.get("/api/v1/hardware").json()
    assert j["profile"] in hardware.PROFILES and j["ramBudgetGb"] >= 0
    assert TestClient(client.app).get("/api/v1/hardware").status_code == 401
