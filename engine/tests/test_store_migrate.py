import sqlite3
from pathlib import Path

from app.store.migrate import migrate

A10_TABLES = {
    "media",
    "media_alias",
    "subtitle_track",
    "subtitle_line",
    "lexeme",
    "user_word",
    "token_override",
    "card",
    "review_log",
    "job",
    "ai_cache",
    "settings",
    "device_profile",
    "schema_migrations",
}


def test_migrate_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "app.db"
    assert migrate(db) == ["0001_1A_initial.sql", "0002_7D_activity.sql", "0003_training.sql"]
    assert migrate(db) == []
    conn = sqlite3.connect(db)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert A10_TABLES <= tables
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] == 3
