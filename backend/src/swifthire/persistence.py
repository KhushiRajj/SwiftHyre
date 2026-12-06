from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any


SCHEMA_VERSION = 1
UNIQUE_FIELDS = {
    ('recruiters', ''): 'email',
    ('jobs', ''): 'public_slug',
}


def key_for_record(item: Any, index: int) -> str:
    if isinstance(item, dict):
        for field in ('id', 'object_key', 'token', 'email'):
            value = item.get(field)
            if value is not None:
                return str(value)
    return str(index)


def unique_value_for_record(namespace: str, collection: str, key: str, item: Any) -> str | None:
    if not isinstance(item, dict):
        return None
    if namespace == 'recruiters' and collection == '' and item.get('email'):
        return str(item['email']).strip().lower()
    if namespace == 'jobs' and collection == '' and item.get('public_slug'):
        return str(item['public_slug']).strip()
    return None


def decompose_namespace(value: Any) -> tuple[str, dict[str, tuple[str, dict[str, tuple[str, int, str | None]]]]]:
    collections: dict[str, tuple[str, dict[str, tuple[str, int, str | None]]]] = {}
    if isinstance(value, list):
        rows = {}
        for index, item in enumerate(value):
            key = key_for_record(item, index)
            rows[key] = (json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(',', ':')), index, None)
        collections[''] = ('list', rows)
        return 'list', collections
    if isinstance(value, dict):
        collections[''] = ('dict', {})
        for section, content in value.items():
            if isinstance(content, list):
                rows = {}
                for index, item in enumerate(content):
                    key = key_for_record(item, index)
                    rows[key] = (json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(',', ':')), index, None)
                collections[str(section)] = ('list', rows)
            elif isinstance(content, dict):
                rows = {
                    str(key): (json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(',', ':')), index, None)
                    for index, (key, item) in enumerate(content.items())
                }
                collections[str(section)] = ('map', rows)
            else:
                collections[str(section)] = ('value', {
                    '__value__': (json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(',', ':')), 0, None)
                })
        return 'dict', collections
    collections[''] = ('value', {'__value__': (json.dumps(value, ensure_ascii=False, separators=(',', ':')), 0, None)})
    return 'value', collections


def compose_namespace(collection_rows, record_rows) -> Any | None:
    if not collection_rows:
        return None
    metadata = {row['collection']: row['kind'] for row in collection_rows}
    root_kind = metadata.get('', 'dict')
    contents: dict[str, list[tuple[str, Any, int]]] = {}
    for row in record_rows:
        contents.setdefault(row['collection'], []).append((row['record_key'], json.loads(row['payload']), row['ordinal']))
    if root_kind == 'list':
        return [item for _, item, _ in contents.get('', [])]
    if root_kind == 'value':
        records = contents.get('', [])
        return records[0][1] if records else None
    result = {}
    for collection, kind in metadata.items():
        if not collection:
            continue
        records = contents.get(collection, [])
        if kind == 'list':
            result[collection] = [item for _, item, _ in records]
        elif kind == 'map':
            result[collection] = {key: item for key, item, _ in records}
        elif kind == 'value':
            result[collection] = records[0][1] if records else None
    return result


class StateConflict(RuntimeError):
    """Raised when a write is based on a stale copy of the same entity."""

    def __init__(self, namespace: str, message: str, affected_namespaces: set[str] | None = None) -> None:
        super().__init__(message)
        self.namespace = namespace
        self.affected_namespaces = affected_namespaces or {namespace}


class StateStore:
    """Transactional SQLite persistence with per-record writes and legacy migration.

    Service APIs still exchange Python collections, while persisted records are
    split into independently updated rows. This limits cross-process lost updates
    when one service changes a record while another has a stale in-memory view.
    """

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = RLock()
        self._snapshots: dict[str, tuple[str, dict[str, dict[str, tuple[str, int, str | None]]]]] = {}
        if path != ':memory:':
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute('PRAGMA foreign_keys = ON')
        self._connection.execute('PRAGMA busy_timeout = 30000')
        if path != ':memory:':
            self._connection.execute('PRAGMA journal_mode = WAL')
            self._connection.execute('PRAGMA synchronous = FULL')
        self._migrate()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._connection

    @property
    def lock(self) -> RLock:
        return self._lock

    def _migrate(self) -> None:
        with self._lock:
            self._connection.executescript('''
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS service_collections (
                    namespace TEXT NOT NULL,
                    collection TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    PRIMARY KEY(namespace, collection)
                );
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
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_service_records_unique
                    ON service_records(namespace, collection, unique_value)
                    WHERE unique_value IS NOT NULL;
                CREATE INDEX IF NOT EXISTS idx_service_records_updated
                    ON service_records(namespace, updated_at);
                CREATE TABLE IF NOT EXISTS service_state (
                    name TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
            ''')
            versions = {row['version'] for row in self._connection.execute('SELECT version FROM schema_migrations')}
            if SCHEMA_VERSION not in versions:
                self._connection.execute(
                    'INSERT INTO schema_migrations(version, applied_at) VALUES(?, ?)',
                    (SCHEMA_VERSION, datetime.now(timezone.utc).isoformat()),
                )
            legacy = self._connection.execute('SELECT name, value FROM service_state').fetchall()
            if self._connection.in_transaction:
                self._connection.commit()
            self._connection.execute('BEGIN IMMEDIATE')
            try:
                for row in legacy:
                    has_new_records = self._connection.execute(
                        'SELECT 1 FROM service_collections WHERE namespace=? LIMIT 1', (row['name'],)
                    ).fetchone()
                    if has_new_records:
                        continue
                    try:
                        value = json.loads(row['value'])
                    except json.JSONDecodeError:
                        continue
                    root_kind, collections = self._decompose(value)
                    self._write_full_namespace(row['name'], root_kind, collections)
                    self._connection.execute('DELETE FROM service_state WHERE name=?', (row['name'],))
                self._connection.commit()
            except Exception:
                self._connection.rollback()
                raise

    @staticmethod
    def _key_for(item: Any, index: int) -> str:
        return key_for_record(item, index)

    @staticmethod
    def _unique_value(namespace: str, collection: str, key: str, item: Any) -> str | None:
        return unique_value_for_record(namespace, collection, key, item)

    @classmethod
    def _decompose(cls, value: Any):
        return decompose_namespace(value)

    @classmethod
    def _compose(cls, collection_rows, record_rows):
        return compose_namespace(collection_rows, record_rows)

    def _write_full_namespace(self, namespace: str, root_kind: str, collections) -> None:
        for collection, (kind, rows) in collections.items():
            self._connection.execute(
                'INSERT INTO service_collections(namespace, collection, kind) VALUES(?,?,?) '
                'ON CONFLICT(namespace, collection) DO UPDATE SET kind=excluded.kind',
                (namespace, collection, kind),
            )
            for key, (payload, ordinal, _) in rows.items():
                item = json.loads(payload)
                self._connection.execute(
                    'INSERT INTO service_records(namespace, collection, record_key, payload, ordinal, unique_value, updated_at) VALUES(?,?,?,?,?,?,?) '
                    'ON CONFLICT(namespace, collection, record_key) DO UPDATE SET payload=excluded.payload, ordinal=excluded.ordinal, unique_value=excluded.unique_value, updated_at=excluded.updated_at',
                    (namespace, collection, key, payload, ordinal, self._unique_value(namespace, collection, key, item), datetime.now(timezone.utc).isoformat()),
                )

    def _read_namespace(self, namespace: str):
        collections = self._connection.execute(
            'SELECT collection, kind FROM service_collections WHERE namespace=? ORDER BY collection', (namespace,)
        ).fetchall()
        if not collections:
            return None
        records = self._connection.execute(
            'SELECT collection, record_key, payload, ordinal FROM service_records WHERE namespace=? ORDER BY collection, ordinal, record_key',
            (namespace,),
        )
        return compose_namespace(collections, records)

    def load(self, name: str) -> Any | None:
        with self._lock:
            value = self._read_namespace(name)
            if value is None:
                row = self._connection.execute('SELECT value FROM service_state WHERE name=?', (name,)).fetchone()
                if row is None:
                    return None
                value = json.loads(row['value'])
                root_kind, collections = self._decompose(value)
                self._connection.execute('BEGIN IMMEDIATE')
                self._write_full_namespace(name, root_kind, collections)
                self._connection.execute('DELETE FROM service_state WHERE name=?', (name,))
                self._connection.commit()
            root_kind, collections = self._decompose(value)
            self._snapshots[name] = (root_kind, collections)
            return value

    def save(self, name: str, value: Any) -> None:
        self.save_many({name: value})

    def _apply_namespace_changes(self, name: str, updated, old) -> None:
        for collection, (kind, rows) in updated.items():
            self._connection.execute(
                'INSERT INTO service_collections(namespace, collection, kind) VALUES(?,?,?) '
                'ON CONFLICT(namespace, collection) DO UPDATE SET kind=excluded.kind',
                (name, collection, kind),
            )
            old_rows = old.get(collection, (kind, {}))[1]
            for key, (payload, ordinal, _) in rows.items():
                baseline = old_rows.get(key)
                if baseline == (payload, ordinal, None):
                    continue
                actual = self._connection.execute(
                    'SELECT payload, ordinal FROM service_records WHERE namespace=? AND collection=? AND record_key=?',
                    (name, collection, key),
                ).fetchone()
                if baseline is None:
                    if actual is not None:
                        if actual['payload'] == payload and actual['ordinal'] == ordinal:
                            continue
                        raise StateConflict(name, f'{name}/{collection}/{key} was created concurrently; reload and retry.')
                elif actual is None or actual['payload'] != baseline[0] or actual['ordinal'] != baseline[1]:
                    raise StateConflict(name, f'{name}/{collection}/{key} changed concurrently; reload and retry.')
                item = json.loads(payload)
                self._connection.execute(
                    'INSERT INTO service_records(namespace, collection, record_key, payload, ordinal, unique_value, updated_at) VALUES(?,?,?,?,?,?,?) '
                    'ON CONFLICT(namespace, collection, record_key) DO UPDATE SET payload=excluded.payload, ordinal=excluded.ordinal, unique_value=excluded.unique_value, updated_at=excluded.updated_at',
                    (name, collection, key, payload, ordinal, self._unique_value(name, collection, key, item), datetime.now(timezone.utc).isoformat()),
                )
            for key, (payload, ordinal, _) in old_rows.items():
                if key in rows:
                    continue
                actual = self._connection.execute(
                    'SELECT payload, ordinal FROM service_records WHERE namespace=? AND collection=? AND record_key=?',
                    (name, collection, key),
                ).fetchone()
                if actual is None:
                    continue
                if actual['payload'] != payload or actual['ordinal'] != ordinal:
                    raise StateConflict(name, f'{name}/{collection}/{key} changed before deletion; reload and retry.')
                self._connection.execute(
                    'DELETE FROM service_records WHERE namespace=? AND collection=? AND record_key=?',
                    (name, collection, key),
                )
        for collection in old.keys() - updated.keys():
            old_rows = old[collection][1]
            for key, (payload, ordinal, _) in old_rows.items():
                actual = self._connection.execute(
                    'SELECT payload, ordinal FROM service_records WHERE namespace=? AND collection=? AND record_key=?',
                    (name, collection, key),
                ).fetchone()
                if actual is None:
                    continue
                if actual['payload'] != payload or actual['ordinal'] != ordinal:
                    raise StateConflict(name, f'{name}/{collection}/{key} changed before deletion; reload and retry.')
                self._connection.execute(
                    'DELETE FROM service_records WHERE namespace=? AND collection=? AND record_key=?',
                    (name, collection, key),
                )
            self._connection.execute('DELETE FROM service_collections WHERE namespace=? AND collection=?', (name, collection))
        self._connection.execute('DELETE FROM service_state WHERE name=?', (name,))

    def save_many(self, values: dict[str, Any]) -> None:
        if not values:
            return
        updates = {name: self._decompose(value) for name, value in values.items()}
        with self._lock:
            baselines = {}
            for name, (root_kind, updated) in updates.items():
                previous = self._snapshots.get(name)
                if previous is None:
                    self.load(name)
                    previous = self._snapshots.get(name, (root_kind, {}))
                baselines[name] = previous[1]
            self._connection.execute('BEGIN IMMEDIATE')
            try:
                for name, (root_kind, updated) in updates.items():
                    self._apply_namespace_changes(name, updated, baselines[name])
                self._connection.commit()
            except Exception as exc:
                self._connection.rollback()
                if isinstance(exc, StateConflict):
                    raise StateConflict(exc.namespace, str(exc), set(updates)) from exc
                if isinstance(exc, sqlite3.IntegrityError):
                    raise StateConflict(next(iter(updates)), 'The write violates a persistent uniqueness constraint.', set(updates)) from exc
                raise
            for name, (root_kind, updated) in updates.items():
                # Keep the caller's own snapshot as the diff base. Records changed
                # by another process remain untouched by this process's next save.
                self._snapshots[name] = (root_kind, updated)

    def backup_to(self, destination: str) -> None:
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, sqlite3.connect(str(target)) as backup:
            self._connection.backup(backup)

    def close(self) -> None:
        with self._lock:
            self._connection.close()
