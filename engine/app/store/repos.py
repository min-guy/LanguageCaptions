"""Repositories over app.db: media, settings, device_profile, jobs."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Sequence
from typing import Any

from app.contracts import Job, MediaRef
from app.store.db import Database

_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"


class MediaRepo:
    """Database access for media items."""
    def __init__(self, db: Database) -> None:
        self.db = db

    def upsert(self, ref: MediaRef, lang: str | None = None) -> None:
        self.db.execute(
            "INSERT INTO media(id, source, site, source_ref, title, episode, lang, duration_ms) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "source=excluded.source, "
            "site=COALESCE(excluded.site, site), "
            "source_ref=COALESCE(excluded.source_ref, source_ref), "
            "title=COALESCE(excluded.title, title), "
            "episode=COALESCE(excluded.episode, episode), "
            "lang=COALESCE(excluded.lang, lang), "
            "duration_ms=COALESCE(excluded.duration_ms, duration_ms)",
            (ref.mediaId, ref.source, ref.site, ref.url, ref.title, ref.episode, lang,
             ref.durationMs),
        )

    def get(self, media_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM media WHERE id=?", (media_id,))
        return dict(row) if row else None

    def list(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM media ORDER BY added_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def set_position(self, media_id: str, position_ms: int) -> None:
        self.db.execute("UPDATE media SET last_position_ms=? WHERE id=?", (position_ms, media_id))

    def add_track(
        self, track_id: str, media_id: str, lang: str, kind: str, origin: str | None
    ) -> None:
        self.db.execute(
            "INSERT INTO subtitle_track(id, media_id, lang, kind, origin) VALUES (?,?,?,?,?)",
            (track_id, media_id, lang, kind, origin),
        )


class SettingsRepo:
    """Portable user prefs: key -> JSON value in the `settings` table."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, key: str, default: Any = None) -> Any:
        row = self.db.query_one("SELECT value_json FROM settings WHERE key=?", (key,))
        return json.loads(row["value_json"]) if row else default

    def set(self, key: str, value: Any) -> None:
        self.db.execute(
            "INSERT INTO settings(key, value_json) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
            (key, json.dumps(value)),
        )

    def delete(self, key: str) -> None:
        self.db.execute("DELETE FROM settings WHERE key=?", (key,))

    def all(self) -> dict[str, Any]:
        return {r["key"]: json.loads(r["value_json"]) for r in self.db.query("SELECT * FROM settings")}


class DeviceProfileRepo:
    """Per-machine data (hardware probe result, selected models), keyed by machine id."""

    def __init__(self, db: Database, machine_id: str) -> None:
        self.db = db
        self.machine_id = machine_id

    def _row(self) -> Any:
        return self.db.query_one(
            "SELECT * FROM device_profile WHERE machine_id=?", (self.machine_id,)
        )

    def _upsert(self, column: str, value: Any) -> None:
        assert column in ("hardware_json", "selected_models_json")
        self.db.execute(
            f"INSERT INTO device_profile(machine_id, {column}) VALUES (?,?) "
            f"ON CONFLICT(machine_id) DO UPDATE SET {column}=excluded.{column}, "
            f"updated_at={_NOW}",
            (self.machine_id, json.dumps(value)),
        )

    def get_hardware(self) -> dict[str, Any] | None:
        row = self._row()
        return json.loads(row["hardware_json"]) if row and row["hardware_json"] else None

    def set_hardware(self, hardware: dict[str, Any]) -> None:
        self._upsert("hardware_json", hardware)

    def get_selected_models(self) -> dict[str, str]:
        row = self._row()
        return json.loads(row["selected_models_json"]) if row and row["selected_models_json"] else {}

    def set_selected_models(self, models: dict[str, str]) -> None:
        self._upsert("selected_models_json", models)


class JobRepo:
    """Job rows. Extra fields without a column (message, result, waiting) live in payload_json:
    `{"payload": {...}, "message": str|None, "result": {...}|None, "waiting": bool}`."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _meta(row: Any) -> dict[str, Any]:
        try:
            meta = json.loads(row["payload_json"]) if row["payload_json"] else {}
        except ValueError:
            meta = {}
        return meta if isinstance(meta, dict) else {}

    def to_job(self, row: Any) -> Job:
        meta = self._meta(row)
        return Job(
            id=row["id"],
            kind=row["kind"],
            mediaId=row["media_id"] or meta.get("mediaId"),
            status=row["status"],
            progress=min(1.0, max(0.0, row["progress"])),
            message=meta.get("message"),
            error=row["error"],
            result=meta.get("result"),
            payload=meta.get("payload"),
            createdAt=row["created_at"],
            updatedAt=row["updated_at"],
        )

    def create(self, kind: str, payload: dict[str, Any], media_id: str | None = None) -> Job:
        job_id = uuid.uuid4().hex
        meta: dict[str, Any] = {"payload": payload, "message": "Queued", "mediaId": media_id}
        if media_id is not None and not self.db.query_one(
            "SELECT 1 FROM media WHERE id=?", (media_id,)
        ):
            media_id = None  # FK: a job may be created before its media row exists
        self.db.execute(
            "INSERT INTO job(id, kind, media_id, status, progress, payload_json) "
            "VALUES (?,?,?,?,?,?)",
            (job_id, kind, media_id, "queued", 0.0, json.dumps(meta)),
        )
        return self.get(job_id)  # type: ignore[return-value]

    def get_row(self, job_id: str) -> Any:
        return self.db.query_one("SELECT * FROM job WHERE id=?", (job_id,))

    def get(self, job_id: str) -> Job | None:
        row = self.get_row(job_id)
        return self.to_job(row) if row else None

    def meta(self, job_id: str) -> dict[str, Any]:
        row = self.get_row(job_id)
        return self._meta(row) if row else {}

    def list(self, statuses: tuple[str, ...] | None = None, limit: int = 200) -> list[Job]:
        if statuses:
            marks = ",".join("?" * len(statuses))
            rows = self.db.query(
                f"SELECT * FROM job WHERE status IN ({marks}) "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (*statuses, limit),
            )
        else:
            rows = self.db.query(
                "SELECT * FROM job ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
            )
        return [self.to_job(r) for r in rows]

    def queued_rows(self) -> Sequence[sqlite3.Row]:
        return self.db.query("SELECT * FROM job WHERE status IN ('queued','waiting_network') ORDER BY created_at, rowid")

    def update(
        self,
        job_id: str,
        *,
        status: str | None = None,
        progress: float | None = None,
        error: str | None = None,
        clear_error: bool = False,
        **meta_updates: Any,
    ) -> Job | None:
        """Update columns and/or meta keys (message, result, waiting)."""
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM job WHERE id=?", (job_id,)).fetchone()
            if row is None:
                return None
            meta = self._meta(row)
            meta.update(meta_updates)
            conn.execute(
                f"UPDATE job SET status=?, progress=?, error=?, payload_json=?, "
                f"updated_at={_NOW} WHERE id=?",
                (
                    status or row["status"],
                    row["progress"] if progress is None else progress,
                    None if clear_error else (error if error is not None else row["error"]),
                    json.dumps(meta),
                    job_id,
                ),
            )
        return self.get(job_id)
