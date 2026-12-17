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


def test_thumbnail_of_a_short_video_with_unknown_length(lib: Path, mkv: Path, tmp_path: Path) -> None:  # noqa: F811
    """5 s in is past the end of a 5 s video: the first frame is used, and no empty file is cached."""
    from app.contracts import MediaRef

    client, app = make_test_client(tmp_path / "data")
    ctx = app.state.engine
    ctx.media.upsert(MediaRef(mediaId="short", source="local", title="Short"), "ja")
    ctx.db.execute("UPDATE media SET local_path=?, duration_ms=NULL WHERE id='short'", (str(mkv),))
    with client:
        thumbs = tmp_path / "data"
        th = client.get("/api/v1/media/short/thumb", params={"token": "test-token"}, headers={"Authorization": ""})
        assert th.status_code == 200 and th.content[:4] == b"RIFF"
        cached = [p for p in thumbs.rglob("short.webp")]
        assert cached and all(p.stat().st_size > 0 for p in cached)
        assert not [p for p in thumbs.rglob("*.tmp.webp")]


def test_streamed_item_plays_its_downloaded_copy_or_points_to_its_page(lib: Path, mkv: Path, tmp_path: Path) -> None:  # noqa: F811
    from app.contracts import MediaRef
    from app.media.identity import link

    client, app = make_test_client(tmp_path / "data")
    ctx = app.state.engine
    ctx.media.upsert(MediaRef(mediaId="site:ep1", source="site", url="https://ondemand.example/watch/ep-1", title="Ep 1"), "ko")
    with client:
        info = client.get("/api/v1/media/site:ep1/playback").json()
        assert info["status"] == "missing" and info["pageUrl"] == "https://ondemand.example/watch/ep-1"
        ctx.media.upsert(MediaRef(mediaId="copy1", source="local", title="Ep 1"), "ko")
        ctx.db.execute("UPDATE media SET local_path=? WHERE id='copy1'", (str(mkv),))
        link(ctx, "copy1", "site:ep1", "offline_copy")
        info = client.get("/api/v1/media/site:ep1/playback").json()
        assert info["status"] == "ready" and info["streamPath"] == "/api/v1/media/site:ep1/stream"
        assert client.get("/api/v1/media/site:ep1/stream", headers={"Range": "bytes=0-3"}).status_code in (200, 206)


def test_add_with_move_leaves_no_copy_behind(lib: Path, mkv: Path, tmp_path: Path) -> None:  # noqa: F811
    """A video the extension just downloaded is moved into the library, not copied (no second copy in Downloads)."""
    import shutil

    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    src = downloads / "Episode 03.mkv"
    shutil.copy2(mkv, src)
    client, _app = make_test_client(tmp_path / "data")
    with client:
        job = client.post("/api/v1/library/add", json={"sources": [str(src)], "folder": "", "move": True}).json()["jobIds"][0]
        res = _wait_job(client, job)
        assert res["status"] == "done", res
        assert not src.exists()
        assert (lib / "Episode 03.mkv").is_file()
        (item,) = client.get("/api/v1/library").json()["items"]
        assert item["name"] == "Episode 03.mkv" and item["mediaId"]
