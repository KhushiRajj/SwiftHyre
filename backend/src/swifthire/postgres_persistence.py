from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Callable
from uuid import uuid4

from swifthire.persistence import (
    SCHEMA_VERSION,
    StateConflict,
    compose_namespace,
    decompose_namespace,
    unique_value_for_record,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_integrity_error(exc: Exception) -> bool:
    return any(cls.__name__ in {'IntegrityError', 'UniqueViolation', 'FakeIntegrityError'} for cls in type(exc).__mro__)


class PostgresStateStore:
    """PostgreSQL-backed StateStore matching the SQLite StateStore contract."""

    def __init__(self, dsn: str, connect_fn: Callable[[str], Any] | None = None) -> None:
        self.dsn = dsn
        self._connect_fn = connect_fn
        self._lock = RLock()
        self._snapshots: dict[str, tuple[str, dict[str, dict[str, tuple[str, int, str | None]]]]] = {}
        self._migrate()

    @property
    def lock(self) -> RLock:
        return self._lock

    def _connect(self):
        if self._connect_fn is not None:
            return self._connect_fn(self.dsn)
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.dsn, row_factory=dict_row)

    def _migrate(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        '''
                        CREATE TABLE IF NOT EXISTS schema_migrations (
                            version INTEGER PRIMARY KEY,
                            applied_at TEXT NOT NULL
                        )
                        '''
                    )
                    cur.execute(
                        '''
                        CREATE TABLE IF NOT EXISTS service_collections (
                            namespace TEXT NOT NULL,
                            collection TEXT NOT NULL,
                            kind TEXT NOT NULL,
                            PRIMARY KEY(namespace, collection)
                        )
                        '''
                    )
                    cur.execute(
                        '''
                        CREATE TABLE IF NOT EXISTS service_records (
                            namespace TEXT NOT NULL,
                            collection TEXT NOT NULL,
                            record_key TEXT NOT NULL,
                            payload TEXT NOT NULL,
                            ordinal INTEGER NOT NULL DEFAULT 0,
                            unique_value TEXT,
                            updated_at TEXT NOT NULL,
                            PRIMARY KEY(namespace, collection, record_key),
                            FOREIGN KEY(namespace, collection)
                                REFERENCES service_collections(namespace, collection)
                                ON DELETE CASCADE
                        )
                        '''
                    )
                    cur.execute(
                        '''
                        CREATE UNIQUE INDEX IF NOT EXISTS idx_service_records_unique
                            ON service_records(namespace, collection, unique_value)
                            WHERE unique_value IS NOT NULL
                        '''
                    )
                    cur.execute(
                        '''
                        CREATE INDEX IF NOT EXISTS idx_service_records_updated
                            ON service_records(namespace, updated_at)
                        '''
                    )
                    cur.execute('SELECT version FROM schema_migrations')
                    versions = {row['version'] for row in cur.fetchall()}
                    if SCHEMA_VERSION not in versions:
                        cur.execute(
                            'INSERT INTO schema_migrations(version, applied_at) VALUES (%s, %s) ON CONFLICT (version) DO NOTHING',
                            (SCHEMA_VERSION, _now()),
                        )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _read_namespace(self, cur, namespace: str) -> Any | None:
        cur.execute(
            'SELECT collection, kind FROM service_collections WHERE namespace = %s ORDER BY collection',
            (namespace,),
        )
        collections = cur.fetchall()
        if not collections:
            return None
        cur.execute(
            'SELECT collection, record_key, payload, ordinal FROM service_records WHERE namespace = %s ORDER BY collection, ordinal, record_key',
            (namespace,),
        )
        records = cur.fetchall()
        return compose_namespace(collections, records)

    def load(self, name: str) -> Any | None:
        with self._lock:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    value = self._read_namespace(cur, name)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            if value is None:
                return None
            root_kind, collections = decompose_namespace(value)
            self._snapshots[name] = (root_kind, collections)
            return value

    def save(self, name: str, value: Any) -> None:
        self.save_many({name: value})

    @staticmethod
    def _lock_and_fetch_record(cur, name: str, collection: str, key: str):
        cur.execute(
            'SELECT payload, ordinal FROM service_records WHERE namespace = %s AND collection = %s AND record_key = %s FOR UPDATE',
            (name, collection, key),
        )
        return cur.fetchone()

    def _delete_removed_records(self, cur, name: str, collection: str, old_rows, keep_keys: set[str] | frozenset[str] = frozenset()) -> None:
        for key, (payload, ordinal, _) in old_rows.items():
            if key in keep_keys:
                continue
            actual = self._lock_and_fetch_record(cur, name, collection, key)
            if actual is None:
                continue
            if actual['payload'] != payload or actual['ordinal'] != ordinal:
                raise StateConflict(name, f'{name}/{collection}/{key} changed before deletion; reload and retry.')
            cur.execute(
                'DELETE FROM service_records WHERE namespace = %s AND collection = %s AND record_key = %s',
                (name, collection, key),
            )

    def _apply_namespace_changes(self, cur, name: str, updated, old) -> None:
        for collection, (kind, rows) in updated.items():
            cur.execute(
                'INSERT INTO service_collections(namespace, collection, kind) VALUES (%s, %s, %s) '
                'ON CONFLICT(namespace, collection) DO UPDATE SET kind = EXCLUDED.kind',
                (name, collection, kind),
            )
            old_rows = old.get(collection, (kind, {}))[1]
            for key, (payload, ordinal, _) in rows.items():
                baseline = old_rows.get(key)
                if baseline == (payload, ordinal, None):
                    continue
                actual = self._lock_and_fetch_record(cur, name, collection, key)
                item = json.loads(payload)
                unique_val = unique_value_for_record(name, collection, key, item)
                if baseline is None:
                    if actual is not None:
                        if actual['payload'] == payload and actual['ordinal'] == ordinal:
                            continue
                        raise StateConflict(name, f'{name}/{collection}/{key} was created concurrently; reload and retry.')
                    cur.execute(
                        'INSERT INTO service_records(namespace, collection, record_key, payload, ordinal, unique_value, updated_at) '
                        'VALUES (%s, %s, %s, %s, %s, %s, %s)',
                        (name, collection, key, payload, ordinal, unique_val, _now()),
                    )
                else:
                    if actual is None or actual['payload'] != baseline[0] or actual['ordinal'] != baseline[1]:
                        raise StateConflict(name, f'{name}/{collection}/{key} changed concurrently; reload and retry.')
                    cur.execute(
                        'UPDATE service_records SET payload = %s, ordinal = %s, unique_value = %s, updated_at = %s '
                        'WHERE namespace = %s AND collection = %s AND record_key = %s',
                        (payload, ordinal, unique_val, _now(), name, collection, key),
                    )
            self._delete_removed_records(cur, name, collection, old_rows, keep_keys=set(rows))
        for collection in old.keys() - updated.keys():
            self._delete_removed_records(cur, name, collection, old[collection][1])
            cur.execute(
                'DELETE FROM service_collections WHERE namespace = %s AND collection = %s',
                (name, collection),
            )

    def save_many(self, updates: dict[str, Any]) -> None:
        if not updates:
            return
        decomposed = {name: decompose_namespace(value) for name, value in updates.items()}
        with self._lock:
            baselines = {}
            for name, (root_kind, updated) in decomposed.items():
                previous = self._snapshots.get(name)
                if previous is None:
                    self.load(name)
                    previous = self._snapshots.get(name, (root_kind, {}))
                baselines[name] = previous[1]
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    for name, (root_kind, updated) in decomposed.items():
                        self._apply_namespace_changes(cur, name, updated, baselines[name])
                conn.commit()
            except Exception as exc:
                conn.rollback()
                if isinstance(exc, StateConflict):
                    raise StateConflict(exc.namespace, str(exc), set(decomposed)) from exc
                if _is_integrity_error(exc):
                    raise StateConflict(
                        next(iter(decomposed)),
                        'The write violates a persistent uniqueness constraint.',
                        set(decomposed),
                    ) from exc
                raise
            finally:
                conn.close()
            for name, (root_kind, updated) in decomposed.items():
                self._snapshots[name] = (root_kind, updated)

    def backup_to(self, destination: str) -> str:
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute('SELECT DISTINCT namespace FROM service_collections ORDER BY namespace')
                    namespaces = [row['namespace'] for row in cur.fetchall()]
                    snapshot = {ns: self._read_namespace(cur, ns) for ns in namespaces}
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        target.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding='utf-8')
        return str(target)

    def close(self) -> None:
        return None


class PostgresScreeningQueue:
    """Durable PostgreSQL queue using FOR UPDATE SKIP LOCKED for worker claims."""

    def __init__(self, dsn: str, connect_fn: Callable[[str], Any] | None = None) -> None:
        self.dsn = dsn
        self._connect_fn = connect_fn
        self._lock = RLock()
        self._migrate()

    def _connect(self):
        if self._connect_fn is not None:
            return self._connect_fn(self.dsn)
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.dsn, row_factory=dict_row)

    def _migrate(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        '''
                        CREATE TABLE IF NOT EXISTS screening_jobs (
                            id TEXT PRIMARY KEY,
                            job_id TEXT NOT NULL,
                            application_id TEXT NOT NULL,
                            status TEXT NOT NULL,
                            attempts INTEGER NOT NULL DEFAULT 0,
                            error TEXT,
                            result_json TEXT,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )
                        '''
                    )
                    cur.execute(
                        'CREATE INDEX IF NOT EXISTS idx_screening_jobs_status_created ON screening_jobs(status, created_at)'
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def enqueue(self, job_id: str, application_id: str) -> dict:
        with self._lock:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT * FROM screening_jobs WHERE job_id = %s AND application_id = %s "
                        "AND status IN ('queued', 'processing') ORDER BY created_at DESC LIMIT 1",
                        (job_id, application_id),
                    )
                    active = cur.fetchone()
                    if active is not None:
                        conn.commit()
                        return dict(active)
                    item_id, timestamp = str(uuid4()), _now()
                    cur.execute(
                        "INSERT INTO screening_jobs(id, job_id, application_id, status, created_at, updated_at) "
                        "VALUES (%s, %s, %s, 'queued', %s, %s)",
                        (item_id, job_id, application_id, timestamp, timestamp),
                    )
                    cur.execute('SELECT * FROM screening_jobs WHERE id = %s', (item_id,))
                    created = cur.fetchone()
                conn.commit()
                return dict(created)
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def claim_next(self, stale_after_minutes: int = 15) -> dict | None:
        stale_before = (datetime.now(timezone.utc) - timedelta(minutes=stale_after_minutes)).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE screening_jobs SET status = 'queued', error = 'Recovered stale worker claim', updated_at = %s "
                        "WHERE status = 'processing' AND updated_at < %s",
                        (_now(), stale_before),
                    )
                    cur.execute(
                        "SELECT * FROM screening_jobs WHERE status = 'queued' ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED"
                    )
                    row = cur.fetchone()
                    if row is None:
                        conn.commit()
                        return None
                    timestamp = _now()
                    cur.execute(
                        "UPDATE screening_jobs SET status = 'processing', attempts = attempts + 1, updated_at = %s "
                        "WHERE id = %s AND status = 'queued'",
                        (timestamp, row['id']),
                    )
                    cur.execute('SELECT * FROM screening_jobs WHERE id = %s', (row['id'],))
                    claimed = cur.fetchone()
                conn.commit()
                return dict(claimed)
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def finish(self, item_id: str, result: dict) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE screening_jobs SET status = 'completed', error = NULL, result_json = %s, updated_at = %s WHERE id = %s",
                        (json.dumps(result, ensure_ascii=False), _now(), item_id),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def fail(self, item_id: str, error: str, retry: bool = False, result: dict | None = None) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        'UPDATE screening_jobs SET status = %s, error = %s, result_json = %s, updated_at = %s WHERE id = %s',
                        (
                            'queued' if retry else 'failed',
                            error[:1000],
                            json.dumps(result, ensure_ascii=False) if result is not None else None,
                            _now(),
                            item_id,
                        ),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def completed_results(self, job_id: str | None = None) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    if job_id:
                        cur.execute(
                            "SELECT * FROM screening_jobs WHERE status IN ('completed', 'failed') "
                            'AND result_json IS NOT NULL AND job_id = %s ORDER BY updated_at',
                            (job_id,),
                        )
                    else:
                        cur.execute(
                            "SELECT * FROM screening_jobs WHERE status IN ('completed', 'failed') "
                            'AND result_json IS NOT NULL ORDER BY updated_at'
                        )
                    rows = cur.fetchall()
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        return [{**dict(row), 'result': json.loads(row['result_json'])} for row in rows]

    def close(self) -> None:
        return None
