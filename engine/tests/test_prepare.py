"""Translate ahead: queue whole folders/videos to get them ready to watch later."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from test_core_jobs import make
from test_media_library import _wait_job
from test_translators import engine_with_track  # noqa: F401 - fixture

from app.ai import runtime
from app.jobs.registry import KindOptions


def test_translate_ahead_queues_translates_and_skips_ready(engine_with_track: Any) -> None:  # noqa: F811
    client, app, _mid = engine_with_track
    db = app.state.engine.db
    db.execute("INSERT INTO media(id, source, title) VALUES ('m2', 'local', 'No subtitles')")
    runtime.set_override("mt_lines", lambda chunk, src, tgt, **kw: [f"EN:{t}" for t in chunk])
    assert client.get("/api/v1/library/ready").json()["states"] == {"m1": "subtitles", "m2": "none"}

    r = client.post("/api/v1/library/prepare", json={"mediaIds": ["m1", "m2"]}).json()
    assert len(r["jobIds"]) == 1 and r["skipped"] == {"ready": 0, "busy": 0, "noSubtitles": 1}  # m2 has no file
    done = _wait_job(client, r["jobIds"][0])
    assert done["status"] == "done", done
    assert done["result"]["provider"] == "local"
    assert client.get("/api/v1/library/ready").json()["states"]["m1"] == "translated"
    again = client.post("/api/v1/library/prepare", json={"mediaIds": ["m1"]}).json()
    assert again == {"jobIds": [], "skipped": {"ready": 1, "busy": 0, "noSubtitles": 0}}


def test_older_translations_are_redone_only_when_asked(engine_with_track: Any) -> None:  # noqa: F811
    client, app, _mid = engine_with_track
    db = app.state.engine.db
    db.execute("INSERT INTO subtitle_track(id, media_id, lang, kind, origin) VALUES ('ko1-mt-en', 'm1', 'en', 'mt', 'v2')")
    db.execute("INSERT INTO subtitle_line(track_id, idx, start_ms, end_ms, text) VALUES ('ko1-mt-en', 0, 0, 1000, 'old')")
    assert client.get("/api/v1/library/ready").json()["states"]["m1"] == "translated"  # no better translator chosen
    runtime.set_override("mt_lines", lambda chunk, src, tgt, **kw: [f"EN:{t}" for t in chunk])
    assert client.get("/api/v1/library/ready").json()["states"]["m1"] == "older"
    assert client.post("/api/v1/library/prepare", json={"mediaIds": ["m1"], "redo": False}).json()["skipped"]["ready"] == 1
    r = client.post("/api/v1/library/prepare", json={"mediaIds": ["m1"]}).json()
    assert _wait_job(client, r["jobIds"][0])["status"] == "done"
    assert client.get("/api/v1/library/ready").json()["states"]["m1"] == "translated"


def test_one_at_a_time_kinds_never_overlap(tmp_path: Path) -> None:
    lock, running, peak = threading.Lock(), [0], [0]

    def h(payload: dict[str, Any]) -> dict[str, Any]:
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.05)
        with lock:
            running[0] -= 1
        return {}
    q, _ = make(tmp_path, {"solo": h})
    q._opts["solo"] = KindOptions(one_at_a_time=True)
    q.start()
    try:
        ids = [q.enqueue("solo").id for _ in range(4)]
        assert all(q.wait(i, 5).status == "done" for i in ids)
    finally:
        q.stop()
    assert peak[0] == 1
