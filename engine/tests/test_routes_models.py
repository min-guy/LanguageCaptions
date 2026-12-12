from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.ai import hardware
from app.ai.downloads import local_jobs
from app.api.common import make_test_client


@pytest.fixture
def client(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("LLA_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("LLA_FAKE_HW", "low")
    monkeypatch.delenv("LLA_OFFLINE", raising=False)
    hardware.reset_cache()
    c, _ = make_test_client(tmp_path)
    with c:
        yield c
    hardware.reset_cache()


def test_models_low(client: TestClient) -> None:
    j = client.get("/api/v1/models").json()
    by = {m["entry"]["id"]: m for m in j["models"]}
    assert j["hardware"]["profile"] == "low"
    assert by["llm-qwen3-4b-instruct-q4"]["availability"]["status"] == "recommended"
    assert by["llm-qwen3-4b-instruct-q4"]["selected"] is True
    assert by["llm-qwen3-14b-q4"]["availability"]["status"] == "slower"
    assert by["llm-qwen3-32b-q4"]["availability"]["status"] == "unavailable"
    assert by["llm-qwen3-32b-q4"]["availability"]["reason"]
    assert by["llm-qwen3-4b-instruct-q4"]["installed"] is False


def test_select_and_errors(client: TestClient) -> None:
    r = client.post("/api/v1/models/llm-gemma3-4b-q4/select", json={})
    assert r.status_code == 200 and r.json()["selected"]["llm"] == "llm-gemma3-4b-q4"
    by = {m["entry"]["id"]: m for m in client.get("/api/v1/models").json()["models"]}
    assert by["llm-gemma3-4b-q4"]["selected"] and not by["llm-qwen3-4b-instruct-q4"]["selected"]
    assert client.post("/api/v1/models/llm-qwen3-32b-q4/select", json={}).status_code == 409
    assert client.post("/api/v1/models/nope/select", json={}).status_code == 404
    assert client.post("/api/v1/models/nope/download").status_code == 404
    assert client.post("/api/v1/models/llm-qwen3-32b-q4/download").status_code == 409


def test_download_job_offline_waits(client: TestClient) -> None:
    # Offline mode: the job queue keeps the download waiting instead of failing (A13.2 rule 5).
    client.put("/api/v1/settings", json={"offlineMode": True})
    r = client.post("/api/v1/models/asr-whisper-small-int8/download")
    assert r.status_code == 200
    jid = r.json()["jobId"]
    jobs = client.get("/api/v1/jobs").json()["jobs"]
    assert any(j["id"] == jid and j["status"] in ("queued", "running", "waiting_network") for j in jobs)
    m = {x["entry"]["id"]: x for x in client.get("/api/v1/models").json()["models"]}
    assert m["asr-whisper-small-int8"]["downloadJobId"] == jid
    assert local_jobs().active_job_for("asr-whisper-small-int8") is None
