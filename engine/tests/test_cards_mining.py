import base64
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.common import EngineContext, make_test_client


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    p = tmp_path_factory.mktemp("vid") / "test.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=10:s=320x240:r=15",
         "-f", "lavfi", "-i", "sine=f=440:d=10", "-c:v", "mpeg4", "-c:a", "aac", "-shortest", str(p)],
        check=True,
    )
    return p


def setup(tmp_path: Path, clip: Path | None) -> tuple[TestClient, EngineContext, dict[str, str]]:
    client, app = make_test_client(tmp_path)
    ctx: EngineContext = app.state.engine
    ref = {"mediaId": "m1", "source": "local", "title": "T"}
    from app.contracts import MediaRef

    ctx.media.upsert(MediaRef(**ref), lang="ja")  # type: ignore[arg-type]
    if clip:
        ctx.db.execute("UPDATE media SET local_path=? WHERE id='m1'", (str(clip),))
    ctx.db.execute("INSERT INTO lexeme(id, lang, lemma) VALUES (1,'ja','猫')")
    return client, ctx, ref


def body(ref: dict[str, str], **kw: object) -> dict[str, object]:
    return {"template": "sentence", "sentence": "猫がいる", "media": ref, "startMs": 2000, "endMs": 4000, **kw}


def test_create_from_local_media_fast(tmp_path: Path, clip: Path) -> None:
    client, ctx, ref = setup(tmp_path, clip)
    t0 = time.perf_counter()
    r = client.post("/api/v1/cards", json=body(ref, lemmaId=1))
    dt = time.perf_counter() - t0
    assert r.status_code == 200, r.text
    assert dt < 1.0, dt
    card = r.json()["card"]
    assert card["audioPath"].endswith("/audio") and card["imagePath"].endswith("/image")
    a = client.get(f"/api/v1/cards/{card['id']}/audio")
    assert a.status_code == 200 and a.content[:4] == b"OggS"
    i = client.get(f"/api/v1/cards/{card['id']}/image")
    assert i.content[:4] == b"RIFF" and i.content[8:12] == b"WEBP"
    # mined lexeme moved to learning
    assert ctx.db.query_one("SELECT state FROM user_word WHERE lexeme_id=1")["state"] == "learning"  # type: ignore[index]
    # auth required for media
    assert TestClient(client.app).get(f"/api/v1/cards/{card['id']}/audio").status_code == 401


def test_upload_base64_and_validation(tmp_path: Path) -> None:
    client, _, ref = setup(tmp_path, None)
    b64 = base64.b64encode(b"\x00" * 64).decode()
    r = client.post("/api/v1/cards", json=body(ref, audioBase64=b64, audioMime="audio/webm",
                                                  imageBase64=b64, imageMime="image/png"))
    assert r.status_code == 200
    cid = r.json()["card"]["id"]
    assert client.get(f"/api/v1/cards/{cid}/audio").headers["content-type"] == "audio/webm"
    bad = client.post("/api/v1/cards", json=body(ref, audioBase64=b64, audioMime="text/html"))
    assert bad.status_code == 422
    assert client.post("/api/v1/cards", json=body(ref, startMs=5, endMs=1)).status_code == 422
    assert client.get("/api/v1/cards/nope/audio").status_code == 404


def test_known_word_not_demoted(tmp_path: Path) -> None:
    client, ctx, ref = setup(tmp_path, None)
    ctx.db.execute("INSERT INTO user_word(lexeme_id, state) VALUES (1,'known')")
    for tpl in ("word", "cloze", "listening"):
        assert client.post("/api/v1/cards", json=body(ref, template=tpl, lemmaId=1)).status_code == 200
    assert ctx.db.query_one("SELECT state FROM user_word WHERE lexeme_id=1")["state"] == "known"  # type: ignore[index]
