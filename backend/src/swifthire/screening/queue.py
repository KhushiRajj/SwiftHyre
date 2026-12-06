from __future__ import annotations

import sqlite3
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from uuid import uuid4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ScreeningQueue:
    """Durable SQLite queue with transactionally claimed work items."""

    def __init__(self, path: str, connection: sqlite3.Connection | None = None, lock=None) -> None:
        self._owns_connection = connection is None
        if connection is None:
            if path != ':memory:':
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(path, check_same_thread=False, timeout=30)
            self._db.row_factory = sqlite3.Row
        else:
            self._db = connection
        self._lock = lock or RLock()
        self._db.execute('''CREATE TABLE IF NOT EXISTS screening_jobs (
            id TEXT PRIMARY KEY, job_id TEXT NOT NULL, application_id TEXT NOT NULL,
            status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
            error TEXT, result_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )''')
        columns = {row['name'] for row in self._db.execute('PRAGMA table_info(screening_jobs)')}
        if 'result_json' not in columns:
            self._db.execute('ALTER TABLE screening_jobs ADD COLUMN result_json TEXT')
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_screening_jobs_status_created ON screening_jobs(status, created_at)")
        self._db.commit()

    def enqueue(self, job_id: str, application_id: str) -> dict:
        with self._lock:
            self._db.execute('BEGIN IMMEDIATE')
            active = self._db.execute(
                "SELECT * FROM screening_jobs WHERE job_id=? AND application_id=? AND status IN ('queued','processing') ORDER BY created_at DESC LIMIT 1",
                (job_id, application_id),
            ).fetchone()
            if active:
                self._db.commit()
                return dict(active)
            item_id, timestamp = str(uuid4()), _now()
            self._db.execute(
                "INSERT INTO screening_jobs(id,job_id,application_id,status,created_at,updated_at) VALUES(?,?,?,'queued',?,?)",
                (item_id, job_id, application_id, timestamp, timestamp),
            )
            self._db.commit()
            return dict(self._db.execute('SELECT * FROM screening_jobs WHERE id=?', (item_id,)).fetchone())

    def claim_next(self, stale_after_minutes: int = 15) -> dict | None:
        stale_before = (datetime.now(timezone.utc) - timedelta(minutes=stale_after_minutes)).isoformat()
        with self._lock:
            self._db.execute('BEGIN IMMEDIATE')
            self._db.execute(
                "UPDATE screening_jobs SET status='queued', error='Recovered stale worker claim', updated_at=? WHERE status='processing' AND updated_at<?",
                (_now(), stale_before),
            )
            row = self._db.execute("SELECT * FROM screening_jobs WHERE status='queued' ORDER BY created_at,id LIMIT 1").fetchone()
            if row is None:
                self._db.commit()
                return None
            timestamp = _now()
            self._db.execute("UPDATE screening_jobs SET status='processing',attempts=attempts+1,updated_at=? WHERE id=? AND status='queued'", (timestamp, row['id']))
            claimed = self._db.execute('SELECT * FROM screening_jobs WHERE id=?', (row['id'],)).fetchone()
            self._db.commit()
            return dict(claimed)

    def finish(self, item_id: str, result: dict) -> None:
        with self._lock:
            self._db.execute("UPDATE screening_jobs SET status='completed',error=NULL,result_json=?,updated_at=? WHERE id=?", (json.dumps(result, ensure_ascii=False), _now(), item_id))
            self._db.commit()

    def fail(self, item_id: str, error: str, retry: bool = False, result: dict | None = None) -> None:
        with self._lock:
            self._db.execute("UPDATE screening_jobs SET status=?,error=?,result_json=?,updated_at=? WHERE id=?", ('queued' if retry else 'failed', error[:1000], json.dumps(result, ensure_ascii=False) if result is not None else None, _now(), item_id))
            self._db.commit()

    def completed_results(self, job_id: str | None = None) -> list[dict]:
        with self._lock:
            if job_id:
                rows = self._db.execute("SELECT * FROM screening_jobs WHERE status IN ('completed','failed') AND result_json IS NOT NULL AND job_id=? ORDER BY updated_at", (job_id,)).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM screening_jobs WHERE status IN ('completed','failed') AND result_json IS NOT NULL ORDER BY updated_at").fetchall()
        return [{**dict(row), 'result': json.loads(row['result_json'])} for row in rows]

    def close(self) -> None:
        with self._lock:
            if self._owns_connection:
                self._db.close()
