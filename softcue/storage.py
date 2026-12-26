from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .crypto import protect, unprotect
from .models import (
    DistractionEvent,
    EventTrigger,
    SessionConfig,
    SessionSummary,
)
from .paths import database_path, snapshot_dir


class DataStore:
    def __init__(self, db_path: Path | None = None, evidence_dir: Path | None = None) -> None:
        self.db_path = db_path or database_path()
        self.evidence_dir = evidence_dir or snapshot_dir()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(self.db_path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._initialize()

    def _initialize(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    ended_at REAL,
                    planned_minutes INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    study_seconds REAL NOT NULL DEFAULT 0,
                    distracted_seconds REAL NOT NULL DEFAULT 0,
                    break_seconds REAL NOT NULL DEFAULT 0,
                    completed_rounds INTEGER NOT NULL DEFAULT 0,
                    stats_available INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    triggered_at REAL NOT NULL,
                    reason TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    review_state TEXT NOT NULL DEFAULT 'unreviewed',
                    webcam_path TEXT,
                    screen_path TEXT,
                    created_at REAL NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );
                """
            )
            self._ensure_session_stats_columns()

    def _ensure_session_stats_columns(self) -> None:
        columns = {
            str(row["name"])
            for row in self._connection.execute(
                "PRAGMA table_info(sessions)"
            ).fetchall()
        }
        additions = {
            "study_seconds": "REAL NOT NULL DEFAULT 0",
            "distracted_seconds": "REAL NOT NULL DEFAULT 0",
            "break_seconds": "REAL NOT NULL DEFAULT 0",
            "completed_rounds": "INTEGER NOT NULL DEFAULT 0",
            "stats_available": "INTEGER NOT NULL DEFAULT 0",
        }
        for name, definition in additions.items():
            if name not in columns:
                self._connection.execute(
                    f"ALTER TABLE sessions ADD COLUMN {name} {definition}"
                )

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def start_session(self, config: SessionConfig, now: float | None = None) -> str:
        session_id = uuid.uuid4().hex
        started_at = now if now is not None else time.time()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO sessions
                (id, goal, started_at, planned_minutes, status, config_json,
                 stats_available)
                VALUES (?, ?, ?, ?, 'active', ?, 1)
                """,
                (
                    session_id,
                    config.goal,
                    started_at,
                    config.duration_minutes,
                    json.dumps(asdict(config)),
                ),
            )
        return session_id

    def update_session_progress(
        self,
        session_id: str,
        study_seconds: float,
        distracted_seconds: float,
        break_seconds: float,
        completed_rounds: int,
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                UPDATE sessions
                SET study_seconds = ?,
                    distracted_seconds = ?,
                    break_seconds = ?,
                    completed_rounds = ?,
                    stats_available = 1
                WHERE id = ?
                """,
                (
                    max(0.0, study_seconds),
                    max(0.0, distracted_seconds),
                    max(0.0, break_seconds),
                    max(0, completed_rounds),
                    session_id,
                ),
            )

    def end_session(
        self, session_id: str, status: str = "completed", now: float | None = None
    ) -> None:
        ended_at = now if now is not None else time.time()
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE sessions SET ended_at = ?, status = ? WHERE id = ?",
                (ended_at, status, session_id),
            )

    def update_session_config(
        self, session_id: str, config: SessionConfig
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                UPDATE sessions
                SET planned_minutes = ?, config_json = ?
                WHERE id = ?
                """,
                (
                    config.duration_minutes,
                    json.dumps(asdict(config)),
                    session_id,
                ),
            )

    def load_last_session_config(self) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT config_json
                FROM sessions
                ORDER BY started_at DESC
                LIMIT 1
                """
            ).fetchone()
        if row is None:
            return {}
        try:
            value = json.loads(row["config_json"])
            return value if isinstance(value, dict) else {}
        except (TypeError, json.JSONDecodeError):
            return {}

    def list_session_history(
        self, since: float | None = None, limit: int = 500
    ) -> list[SessionSummary]:
        query = """
            SELECT id, goal, started_at, ended_at, planned_minutes, status,
                   study_seconds, distracted_seconds, break_seconds,
                   completed_rounds, stats_available
            FROM sessions
        """
        parameters: tuple[Any, ...]
        if since is None:
            query += " ORDER BY started_at DESC LIMIT ?"
            parameters = (limit,)
        else:
            query += " WHERE started_at >= ? ORDER BY started_at DESC LIMIT ?"
            parameters = (since, limit)
        with self._lock:
            rows = self._connection.execute(query, parameters).fetchall()
        return [
            SessionSummary(
                id=str(row["id"]),
                goal=str(row["goal"]),
                started_at=float(row["started_at"]),
                ended_at=(
                    float(row["ended_at"])
                    if row["ended_at"] is not None
                    else None
                ),
                planned_minutes=int(row["planned_minutes"]),
                status=str(row["status"]),
                study_seconds=float(row["study_seconds"]),
                distracted_seconds=float(row["distracted_seconds"]),
                break_seconds=float(row["break_seconds"]),
                completed_rounds=int(row["completed_rounds"]),
                stats_available=bool(row["stats_available"]),
            )
            for row in rows
        ]

    def add_event(
        self,
        session_id: str,
        trigger: EventTrigger,
        webcam_jpeg: bytes | None,
        screen_jpeg: bytes | None,
        now: float | None = None,
    ) -> DistractionEvent:
        event_id = uuid.uuid4().hex
        created_at = now if now is not None else time.time()
        webcam_path = self._write_snapshot(event_id, "webcam", webcam_jpeg)
        screen_path = self._write_snapshot(event_id, "screen", screen_jpeg)
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO events
                (id, session_id, category, started_at, triggered_at, reason,
                 confidence, review_state, webcam_path, screen_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'unreviewed', ?, ?, ?)
                """,
                (
                    event_id,
                    session_id,
                    trigger.category,
                    trigger.started_at,
                    trigger.triggered_at,
                    trigger.reason,
                    trigger.confidence,
                    webcam_path,
                    screen_path,
                    created_at,
                ),
            )
        return DistractionEvent(
            id=event_id,
            session_id=session_id,
            category=trigger.category,
            started_at=trigger.started_at,
            triggered_at=trigger.triggered_at,
            reason=trigger.reason,
            confidence=trigger.confidence,
            review_state="unreviewed",
            webcam_path=webcam_path,
            screen_path=screen_path,
            created_at=created_at,
        )

    def _write_snapshot(
        self, event_id: str, kind: str, jpeg: bytes | None
    ) -> str | None:
        if not jpeg:
            return None
        target = self.evidence_dir / f"{event_id}_{kind}.dpapi"
        encrypted = protect(jpeg)
        target.write_bytes(encrypted)
        return str(target)

    def read_snapshot(self, path: str | None) -> bytes | None:
        if not path:
            return None
        target = Path(path)
        if not target.exists():
            return None
        return unprotect(target.read_bytes())

    def list_events(self, limit: int = 200) -> list[DistractionEvent]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM events ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [DistractionEvent(**dict(row)) for row in rows]

    def set_review_state(self, event_id: str, state: str) -> None:
        if state not in {"unreviewed", "correct", "false_alarm"}:
            raise ValueError(f"Unsupported review state: {state}")
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE events SET review_state = ? WHERE id = ?", (state, event_id)
            )

    def delete_event(self, event_id: str) -> None:
        with self._lock:
            row = self._connection.execute(
                "SELECT webcam_path, screen_path FROM events WHERE id = ?", (event_id,)
            ).fetchone()
            if row is None:
                return
            self._delete_snapshot_paths(row["webcam_path"], row["screen_path"])
            with self._connection:
                self._connection.execute("DELETE FROM events WHERE id = ?", (event_id,))

    def purge_expired(self, retention_days: int = 7, now: float | None = None) -> int:
        current = now if now is not None else time.time()
        cutoff = current - retention_days * 86400
        with self._lock:
            rows = self._connection.execute(
                "SELECT id, webcam_path, screen_path FROM events WHERE created_at < ?",
                (cutoff,),
            ).fetchall()
            for row in rows:
                self._delete_snapshot_paths(row["webcam_path"], row["screen_path"])
            with self._connection:
                self._connection.execute(
                    "DELETE FROM events WHERE created_at < ?", (cutoff,)
                )
        return len(rows)

    def clear_all(self) -> None:
        with self._lock:
            rows = self._connection.execute(
                "SELECT webcam_path, screen_path FROM events"
            ).fetchall()
            for row in rows:
                self._delete_snapshot_paths(row["webcam_path"], row["screen_path"])
            with self._connection:
                self._connection.execute("DELETE FROM events")
                self._connection.execute("DELETE FROM sessions")

    @staticmethod
    def _delete_snapshot_paths(*paths: str | None) -> None:
        for path in paths:
            if not path:
                continue
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass

    def save_setting(self, key: str, value: Any) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO settings (key, value_json) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
                """,
                (key, json.dumps(value)),
            )

    def load_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._connection.execute(
                "SELECT value_json FROM settings WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value_json"])
        except (TypeError, json.JSONDecodeError):
            return default
