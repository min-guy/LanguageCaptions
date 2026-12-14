"""App data dir layout."""

from pathlib import Path

import pytest


def test_legacy_data_dir_is_merged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.store import paths

    monkeypatch.delenv("LLA_DATA_DIR", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))  # Windows
    old = tmp_path / "language-learning-app"
    (old / "models" / "m").mkdir(parents=True)
    (old / "dict.db").write_text("d")
    (tmp_path / "lla").mkdir()
    (tmp_path / "lla" / "dict.db").write_text("keep")
    paths.migrate_legacy_data_dir()
    assert (tmp_path / "lla" / "models" / "m").is_dir()
    assert (tmp_path / "lla" / "dict.db").read_text(encoding="utf-8") == "keep"  # existing files win
    assert (old / "dict.db").exists() and not (old / "models").exists()
