"""The library as real folders: browse, new folder, add by copy, move/rename keeps media ids, path safety."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from test_media_library import _wait_job, mkv  # noqa: F401  (fixture)

from app.api.common import make_test_client
from app.media import folders


@pytest.fixture()
def lib(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "Library"
    monkeypatch.setenv("LLA_LIBRARY_DIR", str(root))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    return root


def test_paths_cannot_escape(lib: Path) -> None:
    assert folders.resolve("") == lib.resolve()
    for bad in ("..", "a/../../x", ".hidden"):
        with pytest.raises(folders.LibraryError):
            folders.resolve(bad)
    with pytest.raises(folders.LibraryError):
        folders.make_folder("", "a/b")


def test_add_move_rename(lib: Path, mkv: Path, tmp_path: Path) -> None:  # noqa: F811
    client, app = make_test_client(tmp_path / "data")
    api = "/api/v1/library"
    with client:
        assert client.post(f"{api}/folders", json={"name": "Korean"}).json() == {"path": "Korean"}
        assert client.post(f"{api}/folders", json={"parent": "Korean", "name": "Dramas"}).json()["path"] == "Korean/Dramas"
        assert client.post(f"{api}/folders", json={"name": "Korean"}).status_code == 422

        job = client.post(f"{api}/add", json={"sources": [str(mkv)], "folder": "Korean"}).json()["jobIds"][0]
        res = _wait_job(client, job)
        assert res["status"] == "done", res
        assert mkv.exists()  # copied, not moved
        assert (lib / "Korean" / mkv.name).is_file() and (lib / "Korean" / "Show.S01E02.en.srt").is_file()

        page = client.get(api, params={"path": "Korean"}).json()
        assert [f["name"] for f in page["folders"]] == ["Dramas"]
        (item,) = page["items"]
        mid = item["mediaId"]
        assert page["tree"][0]["name"] == "Korean" and page["tree"][0]["children"][0]["name"] == "Dramas"

        r = client.post(f"{api}/move", json={"path": item["path"], "toFolder": "Korean/Dramas", "newName": "Episode 2"})
        assert r.json() == {"path": "Korean/Dramas/Episode 2.mkv"}
        assert (lib / "Korean/Dramas/Episode 2.en.srt").is_file()  # sidecar followed
        assert client.get(f"/api/v1/media/{mid}").json()["media"]["title"] == "Episode 2"
        assert client.get(api, params={"path": "Korean/Dramas"}).json()["items"][0]["mediaId"] == mid

        assert client.post(f"{api}/move", json={"path": "Korean", "newName": "한국어"}).json() == {"path": "한국어"}
        row = app.state.engine.db.query_one("SELECT local_path FROM media WHERE id=?", (mid,))
        assert row["local_path"] == str(lib.resolve() / "한국어/Dramas/Episode 2.mkv")
        assert client.get(f"/api/v1/media/{mid}/stream").status_code in (200, 206)
        th = client.get(f"/api/v1/media/{mid}/thumb", params={"token": "test-token"}, headers={"Authorization": ""})
        assert th.status_code == 200 and th.content[:4] == b"RIFF"
        assert client.post(f"{api}/move", json={"path": "한국어", "toFolder": "한국어/Dramas"}).status_code == 422
        assert client.get(api, params={"path": "../etc"}).status_code == 422

        # delete → Trash (with the sidecar), media forgotten, can't delete the root
        assert client.post(f"{api}/delete", json={"path": ""}).status_code == 422
        assert client.post(f"{api}/delete", json={"path": "한국어/Dramas/Episode 2.mkv"}).json() == {"removed": 1}
        assert not (lib / "한국어/Dramas/Episode 2.mkv").exists() and not (lib / "한국어/Dramas/Episode 2.en.srt").exists()
        if os.name != "nt":  # Windows: it went to the Recycle Bin (send2trash)
            assert (tmp_path / "xdg/Trash/files/Episode 2.mkv").is_file()
            assert (tmp_path / "xdg/Trash/info/Episode 2.mkv.trashinfo").is_file()
        assert client.get(f"/api/v1/media/{mid}").status_code == 404
        assert client.post(f"{api}/delete", json={"path": "한국어"}).json() == {"removed": 0}
        assert client.get(api).json()["folders"] == []


def test_files_dropped_in_are_imported(lib: Path, mkv: Path, tmp_path: Path) -> None:  # noqa: F811
    import shutil

    lib.mkdir(parents=True, exist_ok=True)
    shutil.copy(mkv, lib / "dropped.mkv")
    client, _ = make_test_client(tmp_path / "data")
    with client:
        (item,) = client.get("/api/v1/library").json()["items"]
        assert item["name"] == "dropped.mkv" and item["mediaId"]
