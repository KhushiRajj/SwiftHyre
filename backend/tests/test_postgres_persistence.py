from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from swifthire.persistence import StateConflict, StateStore
from swifthire.postgres_persistence import PostgresScreeningQueue, PostgresStateStore


class FakeDBState:
    """In-memory PostgreSQL table state shared across connections."""

    def __init__(self) -> None:
        self.schema_migrations: dict[int, str] = {}
        self.service_collections: dict[tuple[str, str], str] = {}
        self.service_records: dict[tuple[str, str, str], dict] = {}
        self.screening_jobs: dict[str, dict] = {}

    def snapshot(self) -> tuple[dict, dict, dict, dict]:
        return (
            dict(self.schema_migrations),
            dict(self.service_collections),
            {k: dict(v) for k, v in self.service_records.items()},
            {k: dict(v) for k, v in self.screening_jobs.items()},
        )

    def restore(self, snap: tuple[dict, dict, dict, dict]) -> None:
        sm, sc, sr, sj = snap
        self.schema_migrations = dict(sm)
        self.service_collections = dict(sc)
        self.service_records = {k: dict(v) for k, v in sr.items()}
        self.screening_jobs = {k: dict(v) for k, v in sj.items()}


class FakeIntegrityError(Exception):
    pass


class FakeCursor:
    def __init__(self, conn: FakeConnection) -> None:
        self._conn = conn
        self._rows: list[dict] = []
        self._idx = 0
        self.rowcount = 0

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def execute(self, sql: str, params=None) -> FakeCursor:
        normalized = ' '.join(sql.split())
        self._conn.executed_sql.append((normalized, params))
        self._rows = []
        self._idx = 0
        self.rowcount = 0
        params = tuple(params) if params is not None else ()

        if normalized.startswith('CREATE TABLE') or normalized.startswith('CREATE UNIQUE INDEX') or normalized.startswith('CREATE INDEX'):
            return self

        if normalized == 'SELECT version FROM schema_migrations':
            self._rows = [{'version': v} for v in sorted(self._conn.db.schema_migrations)]
            return self

        if normalized.startswith('INSERT INTO schema_migrations'):
            version, applied_at = params
            if version in self._conn.db.schema_migrations:
                if 'ON CONFLICT (version) DO NOTHING' not in normalized:
                    raise FakeIntegrityError(f'duplicate schema_migrations version: {version}')
                self.rowcount = 0
            else:
                self._conn.db.schema_migrations[version] = applied_at
                self.rowcount = 1
            return self

        if normalized.startswith('SELECT DISTINCT namespace FROM service_collections'):
            namespaces = sorted({ns for ns, _ in self._conn.db.service_collections})
            self._rows = [{'namespace': ns} for ns in namespaces]
            return self

        if normalized.startswith('SELECT collection, kind FROM service_collections WHERE namespace = %s'):
            (ns,) = params
            self._rows = [
                {'collection': col, 'kind': kind}
                for (n, col), kind in sorted(self._conn.db.service_collections.items())
                if n == ns
            ]
            return self

        if normalized.startswith('SELECT collection, record_key, payload, ordinal FROM service_records WHERE namespace = %s'):
            (ns,) = params
            rows = [
                {
                    'collection': col,
                    'record_key': rk,
                    'payload': rec['payload'],
                    'ordinal': rec['ordinal'],
                }
                for (n, col, rk), rec in self._conn.db.service_records.items()
                if n == ns
            ]
            rows.sort(key=lambda r: (r['collection'], r['ordinal'], r['record_key']))
            self._rows = rows
            return self

        if normalized.startswith('INSERT INTO service_collections'):
            ns, col, kind = params
            self._conn.db.service_collections[(ns, col)] = kind
            self.rowcount = 1
            return self

        if normalized == 'SELECT payload, ordinal FROM service_records WHERE namespace = %s AND collection = %s AND record_key = %s FOR UPDATE':
            ns, col, rk = params
            rec = self._conn.db.service_records.get((ns, col, rk))
            self._rows = [{'payload': rec['payload'], 'ordinal': rec['ordinal']}] if rec else []
            return self

        if normalized.startswith('INSERT INTO service_records'):
            ns, col, rk, payload, ordinal, unique_value, updated_at = params
            if 'ON CONFLICT' not in normalized and (ns, col, rk) in self._conn.db.service_records:
                raise FakeIntegrityError(f'duplicate primary key: {(ns, col, rk)}')
            if unique_value is not None:
                for (en, ecol, erk), erec in self._conn.db.service_records.items():
                    if en == ns and ecol == col and erk != rk and erec.get('unique_value') == unique_value:
                        raise FakeIntegrityError(f'duplicate key value violates unique constraint: {unique_value}')
            self._conn.db.service_records[(ns, col, rk)] = {
                'payload': payload,
                'ordinal': ordinal,
                'unique_value': unique_value,
                'updated_at': updated_at,
            }
            self.rowcount = 1
            return self

        if normalized.startswith('UPDATE service_records SET payload = %s, ordinal = %s, unique_value = %s, updated_at = %s WHERE namespace = %s AND collection = %s AND record_key = %s'):
            payload, ordinal, unique_value, updated_at, ns, col, rk = params
            if unique_value is not None:
                for (en, ecol, erk), erec in self._conn.db.service_records.items():
                    if en == ns and ecol == col and erk != rk and erec.get('unique_value') == unique_value:
                        raise FakeIntegrityError(f'duplicate key value violates unique constraint: {unique_value}')
            if (ns, col, rk) in self._conn.db.service_records:
                self._conn.db.service_records[(ns, col, rk)] = {
                    'payload': payload,
                    'ordinal': ordinal,
                    'unique_value': unique_value,
                    'updated_at': updated_at,
                }
                self.rowcount = 1
            return self

        if normalized.startswith('DELETE FROM service_records WHERE namespace = %s AND collection = %s AND record_key = %s'):
            ns, col, rk = params
            if (ns, col, rk) in self._conn.db.service_records:
                del self._conn.db.service_records[(ns, col, rk)]
                self.rowcount = 1
            return self

        if normalized.startswith('DELETE FROM service_collections WHERE namespace = %s AND collection = %s'):
            ns, col = params
            if (ns, col) in self._conn.db.service_collections:
                del self._conn.db.service_collections[(ns, col)]
                self.rowcount = 1
            return self

        if normalized.startswith("SELECT * FROM screening_jobs WHERE job_id = %s AND application_id = %s AND status IN ('queued', 'processing')"):
            job_id, app_id = params
            matches = [
                dict(r)
                for r in self._conn.db.screening_jobs.values()
                if r['job_id'] == job_id and r['application_id'] == app_id and r['status'] in ('queued', 'processing')
            ]
            matches.sort(key=lambda r: r['created_at'], reverse=True)
            self._rows = matches[:1]
            return self

        if normalized.startswith('INSERT INTO screening_jobs'):
            item_id, job_id, app_id, created_at, updated_at = params
            self._conn.db.screening_jobs[item_id] = {
                'id': item_id,
                'job_id': job_id,
                'application_id': app_id,
                'status': 'queued',
                'attempts': 0,
                'error': None,
                'result_json': None,
                'created_at': created_at,
                'updated_at': updated_at,
            }
            self.rowcount = 1
            return self

        if normalized.startswith('SELECT * FROM screening_jobs WHERE id = %s'):
            (item_id,) = params
            rec = self._conn.db.screening_jobs.get(item_id)
            self._rows = [dict(rec)] if rec else []
            return self

        if normalized.startswith("UPDATE screening_jobs SET status = 'queued', error = 'Recovered stale worker claim'"):
            now_ts, stale_before = params
            for rec in self._conn.db.screening_jobs.values():
                if rec['status'] == 'processing' and rec['updated_at'] < stale_before:
                    rec['status'] = 'queued'
                    rec['error'] = 'Recovered stale worker claim'
                    rec['updated_at'] = now_ts
                    self.rowcount += 1
            return self

        if normalized.startswith("SELECT * FROM screening_jobs WHERE status = 'queued' ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED"):
            queued = [dict(r) for r in self._conn.db.screening_jobs.values() if r['status'] == 'queued']
            queued.sort(key=lambda r: (r['created_at'], r['id']))
            self._rows = queued[:1]
            return self

        if normalized.startswith("UPDATE screening_jobs SET status = 'processing', attempts = attempts + 1, updated_at = %s WHERE id = %s AND status = 'queued'"):
            now_ts, item_id = params
            rec = self._conn.db.screening_jobs.get(item_id)
            if rec and rec['status'] == 'queued':
                rec['status'] = 'processing'
                rec['attempts'] += 1
                rec['updated_at'] = now_ts
                self.rowcount = 1
            return self

        if normalized.startswith("UPDATE screening_jobs SET status = 'completed', error = NULL, result_json = %s, updated_at = %s WHERE id = %s"):
            result_json, now_ts, item_id = params
            rec = self._conn.db.screening_jobs.get(item_id)
            if rec:
                rec['status'] = 'completed'
                rec['error'] = None
                rec['result_json'] = result_json
                rec['updated_at'] = now_ts
                self.rowcount = 1
            return self

        if normalized.startswith('UPDATE screening_jobs SET status = %s, error = %s, result_json = %s, updated_at = %s WHERE id = %s'):
            status, error, result_json, now_ts, item_id = params
            rec = self._conn.db.screening_jobs.get(item_id)
            if rec:
                rec['status'] = status
                rec['error'] = error
                rec['result_json'] = result_json
                rec['updated_at'] = now_ts
                self.rowcount = 1
            return self

        if normalized.startswith("SELECT * FROM screening_jobs WHERE status IN ('completed', 'failed') AND result_json IS NOT NULL"):
            if 'AND job_id = %s' in normalized:
                (job_id,) = params
                rows = [
                    dict(r)
                    for r in self._conn.db.screening_jobs.values()
                    if r['status'] in ('completed', 'failed') and r['result_json'] is not None and r['job_id'] == job_id
                ]
            else:
                rows = [
                    dict(r)
                    for r in self._conn.db.screening_jobs.values()
                    if r['status'] in ('completed', 'failed') and r['result_json'] is not None
                ]
            rows.sort(key=lambda r: r['updated_at'])
            self._rows = rows
            return self

        raise AssertionError(f'Unexpected SQL in test fake: {normalized}')

    def fetchone(self):
        if self._idx >= len(self._rows):
            return None
        row = self._rows[self._idx]
        self._idx += 1
        return row

    def fetchall(self):
        rest = self._rows[self._idx :]
        self._idx = len(self._rows)
        return rest


class FakeConnection:
    def __init__(self, db: FakeDBState) -> None:
        self.db = db
        self.executed_sql: list[tuple[str, object]] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self._tx_snapshot = db.snapshot()

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def commit(self) -> None:
        self.commits += 1
        self._tx_snapshot = self.db.snapshot()

    def rollback(self) -> None:
        self.rollbacks += 1
        self.db.restore(self._tx_snapshot)

    def close(self) -> None:
        self.closed = True


def _make_connect_fn(db: FakeDBState, connections: list[FakeConnection] | None = None):
    def _connect(dsn: str):
        conn = FakeConnection(db)
        if connections is not None:
            connections.append(conn)
        return conn

    return _connect


def test_postgres_state_store_initializes_schema_and_roundtrips_namespaces(tmp_path: Path):
    db = FakeDBState()
    conns: list[FakeConnection] = []
    store = PostgresStateStore('postgresql://user:secret@localhost:5432/swifthire', connect_fn=_make_connect_fn(db, conns))

    assert 1 in db.schema_migrations
    assert any('CREATE TABLE IF NOT EXISTS schema_migrations' in sql for sql, _ in conns[0].executed_sql)
    assert any('CREATE TABLE IF NOT EXISTS service_collections' in sql for sql, _ in conns[0].executed_sql)
    assert any('CREATE TABLE IF NOT EXISTS service_records' in sql for sql, _ in conns[0].executed_sql)

    jobs_payload = [
        {'id': 'job-1', 'title': 'Backend Engineer', 'public_slug': 'backend-engineer'},
        {'id': 'job-2', 'title': 'Designer', 'public_slug': 'designer'},
    ]
    screening_payload = {
        'runs': [{'id': 'run-1', 'score': 92}],
        'weights': {'skills': 0.6, 'experience': 0.4},
        'version': 3,
    }
    store.save_many({
        'jobs': jobs_payload,
        'screening': screening_payload,
        'meta': 'v1',
    })

    # Verify fresh store reads identical structure to SQLite StateStore
    sqlite_store = StateStore(':memory:')
    sqlite_store.save_many({
        'jobs': jobs_payload,
        'screening': screening_payload,
        'meta': 'v1',
    })

    fresh_store = PostgresStateStore('postgresql://user:secret@localhost:5432/swifthire', connect_fn=_make_connect_fn(db))
    assert fresh_store.load('jobs') == sqlite_store.load('jobs')
    assert fresh_store.load('screening') == sqlite_store.load('screening')
    assert fresh_store.load('meta') == sqlite_store.load('meta')
    assert fresh_store.load('missing') is None

    backup_file = tmp_path / 'backup.json'
    returned_path = fresh_store.backup_to(str(backup_file))
    assert returned_path == str(backup_file)
    exported = json.loads(backup_file.read_text(encoding='utf-8'))
    assert exported['jobs'] == jobs_payload
    assert exported['screening'] == screening_payload
    assert exported['meta'] == 'v1'


def test_postgres_state_store_detects_concurrent_modification_and_rolls_back():
    db = FakeDBState()
    conns: list[FakeConnection] = []
    store_a = PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_make_connect_fn(db, conns))
    store_b = PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_make_connect_fn(db, conns))

    store_a.save('jobs', [{'id': 'job-1', 'title': 'Initial'}])
    assert store_a.load('jobs') == [{'id': 'job-1', 'title': 'Initial'}]
    assert store_b.load('jobs') == [{'id': 'job-1', 'title': 'Initial'}]

    # Store B updates job-1 concurrently
    store_b.save('jobs', [{'id': 'job-1', 'title': 'Updated By B'}])

    # Store A tries to save stale view alongside a new namespace 'other'
    with pytest.raises(StateConflict) as exc_info:
        store_a.save_many({
            'jobs': [{'id': 'job-1', 'title': 'Updated By A'}],
            'other': {'flag': True},
        })

    assert exc_info.value.affected_namespaces == {'jobs', 'other'}
    # Transaction must have rolled back: 'other' must not exist and 'jobs' keeps B's value
    fresh = PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_make_connect_fn(db))
    assert fresh.load('other') is None
    assert fresh.load('jobs') == [{'id': 'job-1', 'title': 'Updated By B'}]
    assert any(c.rollbacks >= 1 for c in conns)


def test_postgres_state_store_migration_handles_concurrent_startup_idempotently():
    db = FakeDBState()
    conns: list[FakeConnection] = []

    class RacingCursor(FakeCursor):
        def execute(self, sql: str, params=None) -> FakeCursor:
            normalized = ' '.join(sql.split())
            if normalized == 'SELECT version FROM schema_migrations':
                super().execute(sql, params)
                # Simulate another worker inserting version 1 after our SELECT
                self._conn.db.schema_migrations[1] = '2026-01-01T00:00:00+00:00'
                return self
            return super().execute(sql, params)

    class RacingConnection(FakeConnection):
        def cursor(self) -> FakeCursor:
            return RacingCursor(self)

    def _racing_connect(dsn: str):
        conn = RacingConnection(db)
        conns.append(conn)
        return conn

    PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_racing_connect)

    migration_inserts = [
        sql for sql, _ in conns[0].executed_sql
        if sql.startswith('INSERT INTO schema_migrations')
    ]
    assert len(migration_inserts) == 1
    assert 'ON CONFLICT (version) DO NOTHING' in migration_inserts[0]
    assert db.schema_migrations[1] == '2026-01-01T00:00:00+00:00'


def test_postgres_state_store_uniqueness_violation_raises_state_conflict():
    db = FakeDBState()
    store = PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_make_connect_fn(db))
    store.save('recruiters', [{'id': 'rec-1', 'email': 'alice@example.com'}])

    with pytest.raises(StateConflict):
        store.save('recruiters', [
            {'id': 'rec-1', 'email': 'alice@example.com'},
            {'id': 'rec-2', 'email': 'ALICE@example.com'},
        ])


def test_postgres_screening_queue_lifecycle_and_skip_locked():
    db = FakeDBState()
    conns: list[FakeConnection] = []
    queue = PostgresScreeningQueue('postgresql://localhost/swifthire', connect_fn=_make_connect_fn(db, conns))

    first = queue.enqueue('job-1', 'app-1')
    dup = queue.enqueue('job-1', 'app-1')
    assert first['id'] == dup['id']
    assert first['status'] == 'queued'
    assert first['attempts'] == 0

    claimed = queue.claim_next()
    assert claimed is not None
    assert claimed['id'] == first['id']
    assert claimed['status'] == 'processing'
    assert claimed['attempts'] == 1
    assert any('FOR UPDATE SKIP LOCKED' in sql for conn in conns for sql, _ in conn.executed_sql)

    assert queue.claim_next() is None

    queue.finish(claimed['id'], {'score': 88, 'summary': 'Strong fit'})
    completed = queue.completed_results('job-1')
    assert len(completed) == 1
    assert completed[0]['status'] == 'completed'
    assert completed[0]['result'] == {'score': 88, 'summary': 'Strong fit'}

    second = queue.enqueue('job-2', 'app-2')
    claimed2 = queue.claim_next()
    assert claimed2['id'] == second['id']
    queue.fail(second['id'], 'Transient error', retry=True)
    reclaimed2 = queue.claim_next()
    assert reclaimed2 is not None
    assert reclaimed2['id'] == second['id']
    assert reclaimed2['attempts'] == 2

    queue.fail(second['id'], 'Permanent failure', retry=False, result={'score': 0})
    all_results = queue.completed_results()
    assert {r['job_id'] for r in all_results} == {'job-1', 'job-2'}


def test_postgres_state_store_uses_for_update_and_plain_insert_for_new_records():
    db = FakeDBState()
    conns: list[FakeConnection] = []
    store = PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_make_connect_fn(db, conns))

    # Insert new record: must lock with FOR UPDATE and use plain INSERT (no ON CONFLICT)
    conns.clear()
    store.save('jobs', [{'id': 'job-1', 'title': 'First'}])
    insert_sqls = [sql for conn in conns for sql, _ in conn.executed_sql]
    assert any(
        'SELECT payload, ordinal FROM service_records' in sql and 'FOR UPDATE' in sql
        for sql in insert_sqls
    )
    record_inserts = [sql for sql in insert_sqls if sql.startswith('INSERT INTO service_records')]
    assert len(record_inserts) == 1
    assert 'ON CONFLICT' not in record_inserts[0]

    # Update existing record: must lock with FOR UPDATE and use UPDATE
    conns.clear()
    store.save('jobs', [{'id': 'job-1', 'title': 'Second'}])
    update_sqls = [sql for conn in conns for sql, _ in conn.executed_sql]
    assert any(
        'SELECT payload, ordinal FROM service_records' in sql and 'FOR UPDATE' in sql
        for sql in update_sqls
    )
    assert any(sql.startswith('UPDATE service_records SET') for sql in update_sqls)
    assert not any(sql.startswith('INSERT INTO service_records') for sql in update_sqls)

    # Delete existing record: must lock with FOR UPDATE before DELETE
    conns.clear()
    store.save('jobs', [])
    delete_sqls = [sql for conn in conns for sql, _ in conn.executed_sql]
    assert any(
        'SELECT payload, ordinal FROM service_records' in sql and 'FOR UPDATE' in sql
        for sql in delete_sqls
    )
    assert any(sql.startswith('DELETE FROM service_records') for sql in delete_sqls)


def test_postgres_state_store_concurrent_insert_raises_state_conflict():
    db = FakeDBState()
    conns: list[FakeConnection] = []
    store_a = PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_make_connect_fn(db, conns))
    store_b = PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_make_connect_fn(db, conns))

    assert store_a.load('jobs') is None
    assert store_b.load('jobs') is None
    # Pre-seed an empty snapshot on store_b so save_many does not reload store_a's insert
    store_b._snapshots['jobs'] = ('list', {'': ('list', {})})

    store_a.save('jobs', [{'id': 'job-1', 'title': 'Writer A'}])

    with pytest.raises(StateConflict) as exc_info:
        store_b.save_many({
            'jobs': [{'id': 'job-1', 'title': 'Writer B'}],
            'other': {'flag': True},
        })

    assert exc_info.value.affected_namespaces == {'jobs', 'other'}
    fresh = PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_make_connect_fn(db))
    assert fresh.load('jobs') == [{'id': 'job-1', 'title': 'Writer A'}]
    assert fresh.load('other') is None
    assert any(c.rollbacks >= 1 for c in conns)


def test_postgres_state_store_migration_handles_concurrent_startup_idempotently():
    db = FakeDBState()
    conns: list[FakeConnection] = []

    class RacingCursor(FakeCursor):
        def execute(self, sql: str, params=None) -> FakeCursor:
            normalized = ' '.join(sql.split())
            if normalized == 'SELECT version FROM schema_migrations':
                super().execute(sql, params)
                # Simulate another worker inserting version 1 after our SELECT
                self._conn.db.schema_migrations[1] = '2026-01-01T00:00:00+00:00'
                return self
            return super().execute(sql, params)

    class RacingConnection(FakeConnection):
        def cursor(self) -> FakeCursor:
            return RacingCursor(self)

    def _racing_connect(dsn: str):
        conn = RacingConnection(db)
        conns.append(conn)
        return conn

    PostgresStateStore('postgresql://localhost/swifthire', connect_fn=_racing_connect)

    migration_inserts = [
        sql for sql, _ in conns[0].executed_sql
        if sql.startswith('INSERT INTO schema_migrations')
    ]
    assert len(migration_inserts) == 1
    assert 'ON CONFLICT (version) DO NOTHING' in migration_inserts[0]
    assert db.schema_migrations[1] == '2026-01-01T00:00:00+00:00'
