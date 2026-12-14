"""Apply numbered SQL migrations (NNNN_<ws>_<name>.sql) idempotently."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NAME_RE = re.compile(r"^(\d{4})_.+\.sql$")


def connect(path: str | Path, *, shared: bool = False) -> sqlite3.Connection:
    """`shared=True`: usable from any thread (caller serializes access)."""
    conn = sqlite3.connect(
        str(path), timeout=5.0, isolation_level=None, check_same_thread=not shared
    )
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def migrate(path: str | Path, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply pending migrations; returns the names applied this call."""
    conn = connect(path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
            "applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')))"
        )
        done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
        applied: list[str] = []
        files = sorted(p for p in migrations_dir.iterdir() if _NAME_RE.match(p.name))
        for f in files:
            m = _NAME_RE.match(f.name)
            assert m
            version = int(m.group(1))
            if version in done:
                continue
            conn.execute("BEGIN IMMEDIATE")
            try:
                for stmt in _split(f.read_text(encoding="utf-8")):
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations(version, name) VALUES (?, ?)", (version, f.name)
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            applied.append(f.name)
        return applied
    finally:
        conn.close()


def _split(sql: str) -> list[str]:
    """Split a script into complete statements (triggers and `;` inside strings are handled)."""
    import sqlite3

    lines = [ln for ln in sql.splitlines() if not ln.strip().startswith("--")]
    out: list[str] = []
    cur = ""
    for part in "\n".join(lines).split(";"):
        cur += part + ";"
        if sqlite3.complete_statement(cur):
            if cur.strip(" \n;"):
                out.append(cur.strip().rstrip(";").strip())
            cur = ""
    if cur.strip(" \n;"):
        out.append(cur.strip().rstrip(";").strip())
    return out
