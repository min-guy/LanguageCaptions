import json
import os
from pathlib import Path

from app.contracts import MediaRef
from app.store import paths
from app.store.db import Database
from app.store.repos import DeviceProfileRepo, JobRepo, MediaRepo, SettingsRepo
from app.store.settings_service import machine_id


def test_repos(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    m = MediaRepo(db)
    m.upsert(MediaRef(mediaId="a", source="local", title="T"))
    m.upsert(MediaRef(mediaId="a", source="local", episode="2"))
    media = m.get("a")
    assert media and media["title"] == "T" and media["episode"] == "2"
    s = SettingsRepo(db)
    s.set("k", {"x": 1})
    assert s.get("k") == {"x": 1} and s.get("zz", 5) == 5
    d1, d2 = DeviceProfileRepo(db, "m1"), DeviceProfileRepo(db, "m2")
    d1.set_selected_models({"asr": "a"})
    d1.set_hardware({"gpu": 1})
    assert d2.get_selected_models() == {} and d1.get_hardware() == {"gpu": 1}
    j = JobRepo(db)
    job = j.create("echo", {"p": 1}, media_id="not-yet")
    assert job.mediaId == "not-yet" and job.status == "queued"
    j.update(job.id, status="running", progress=0.5, message="hi")
    got = j.get(job.id)
    assert got and got.progress == 0.5 and got.message == "hi" and got.payload == {"p": 1}
    row = db.query_one("PRAGMA journal_mode")
    assert row is not None and row[0] == "wal"


def test_machine_id_stable(tmp_path: Path) -> None:
    assert machine_id(tmp_path) == machine_id(tmp_path)


def test_discovery_file(tmp_path: Path) -> None:
    p = paths.write_discovery(1234, directory=tmp_path, data_directory=tmp_path)
    info = json.loads(p.read_text(encoding="utf-8"))
    assert info["port"] == 1234 and info["pid"] > 0
    assert paths.read_discovery(tmp_path) is not None
    if os.name != "nt":  # Windows has no POSIX modes; the data dir is per-user
        assert oct(p.stat().st_mode & 0o777) == "0o600"
    paths.remove_discovery(tmp_path)
    assert paths.read_discovery(tmp_path) is None
    p = paths.write_discovery(1, directory=tmp_path)
    info["pid"] = 2**22 + 12345
    p.write_text(json.dumps({**info, "port": 1}))
    assert paths.read_discovery(tmp_path) is None  # stale pid
