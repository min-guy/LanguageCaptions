from fastapi.testclient import TestClient

from app.api.app import API_PREFIX, create_app, discover_routers
from app.contracts import CONTRACT_VERSION

A32 = [
    ("post", "/pair"),
    ("get", "/health"),
    ("get", "/hardware"),
    ("get", "/models"),
    ("post", "/models/{id}/download"),
    ("post", "/models/{id}/select"),
    ("post", "/sessions"),
    ("post", "/sessions/{id}/tracks"),
    ("post", "/lookup"),
    ("post", "/explain"),
    ("put", "/words/{lemmaId}"),
    ("post", "/cards"),
    ("get", "/review/next"),
    ("post", "/review/{cardId}"),
    ("get", "/media"),
    ("get", "/media/{id}"),
    ("post", "/media/import"),
    ("get", "/settings"),
    ("put", "/settings"),
    ("get", "/jobs"),
    ("get", "/vocab"),
    ("get", "/stats"),
    ("post", "/downloads"),
    ("post", "/media/{id}/link"),
    ("post", "/sessions/{id}/autosync"),
    ("get", "/offline/status"),
    ("post", "/assets/download-all"),
]

client = TestClient(create_app())


def test_discovery_sorted() -> None:
    names = [n for n, _ in discover_routers()]
    assert names == sorted(names)
    assert {"health", "pair", "explain", "ws"} <= set(names)


def test_all_a32_paths_in_openapi() -> None:
    paths = create_app().openapi()["paths"]
    for method, path in A32:
        assert method in paths[API_PREFIX + path], (method, path)


def test_explain_is_event_stream() -> None:
    op = create_app().openapi()["paths"][API_PREFIX + "/explain"]["post"]
    assert "text/event-stream" in op["responses"]["200"]["content"]


def test_health() -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["contractVersion"] == CONTRACT_VERSION == 2


def test_stub_501() -> None:
    h = {"Authorization": "Bearer test-token"}
    r = client.get("/api/v1/stats", headers=h)
    assert r.status_code == 501
    assert r.json() == {"code": "not_implemented", "message": "not implemented"}
    assert client.get("/api/v1/vocab?lang=ja&limit=5", headers=h).status_code == 200  # 3C implemented
    assert client.get("/api/v1/stats").status_code == 401
