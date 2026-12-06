# Supabase PostgreSQL, S3 Storage, and Production Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Supabase PostgreSQL (`PostgresStateStore`, `PostgresScreeningQueue`) and Supabase S3-compatible Storage (`S3CVStorage`) behind SwiftHyre’s existing persistence and storage interfaces, plus production Flask cookie/proxy/secret hardening, while keeping local SQLite + disk as the default.

**Architecture:** Select storage (`S3CVStorage` vs `LocalFileStorage`) via `build_file_storage()` when `S3_BUCKET` is configured, and select persistence (`PostgresStateStore` + `PostgresScreeningQueue` vs SQLite `StateStore` + `ScreeningQueue`) in `create_app()` when `DATABASE_URL` is configured. When `DATABASE_URL` is active, clear `*_service` singletons from `app.extensions` on `teardown_appcontext` and before each `process_one(app)` in `screening/worker.py` so web and worker processes always see fresh Postgres state.

**Tech Stack:** Python 3.11+, Flask 3, `psycopg[binary]>=3.2.0`, `boto3>=1.35.0`, `werkzeug.middleware.proxy_fix.ProxyFix`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-02-supabase-postgres-s3-design.md`

## Global Constraints

- Python 3.11+, Flask 3, `psycopg[binary]>=3.2.0`, `boto3>=1.35.0`, `werkzeug.middleware.proxy_fix.ProxyFix`.
- `PostgresStateStore` must match the actual `StateStore` (`backend/src/swifthire/persistence.py`) contract: `load`, `save`, `save_many`, `backup_to`, and raising `StateConflict` (caught by `__init__.py` to return HTTP `409`).
- `S3CVStorage` must implement `save`, `read`, and `delete`, matching `LocalFileStorage` validation (`StorageError` on empty, non-PDF, or `> 10 MiB` files).
- Never fall back silently from Supabase Postgres/S3 to local SQLite/disk if `DATABASE_URL` or `S3_BUCKET` is configured and unreachable/incomplete.
- Never leave `SECRET_KEY='dev-secret-key'` active in `SWIFTHYRE_ENV=production` (non-`TESTING`); never log `DATABASE_URL` passwords or S3 secret keys.
- All tests must run in CI/sandbox without a live Supabase account using mocked/fake `psycopg` connections and fake `boto3` S3 clients.

## Review Focus

- **Production startup with default or missing `SECRET_KEY`:** `create_app({'SWIFTHYRE_ENV': 'production', 'TESTING': False})` with `SECRET_KEY='dev-secret-key'` or `''` must raise `RuntimeError` rather than booting with an insecure session key — tested in Task 1.
- **Incomplete `S3_BUCKET` configuration:** setting `S3_BUCKET` without `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, or `S3_SECRET_ACCESS_KEY` must raise `StorageError` instead of silently falling back to `LocalFileStorage` — tested in Task 2.
- **S3 `NoSuchKey` vs transient/permission `ClientError`:** `S3CVStorage.read()` must return `None` on `NoSuchKey`/`404` and raise `StorageError` on other S3 errors — tested in Task 2.
- **Optimistic `StateConflict` in `PostgresStateStore.save_many`:** concurrent modification to a record in `service_records` must roll back and raise `StateConflict` — tested in Task 3.
- **Stale `app.extensions` cache across worker iterations / requests:** `create_app()` with `DATABASE_URL` and `worker.process_one(app)` must clear `*_service` keys so newly persisted records are visible — tested in Task 4.

---

### Task 1: Config, Dependencies & Production Flask Hardening

**Files:**
- Modify: `backend/pyproject.toml`
- Modify: `backend/src/swifthire/config.py`
- Modify: `.env.example`
- Modify: `backend/src/swifthire/__init__.py`
- Test: `backend/tests/test_production_config.py`

**Interfaces:**
- Produces:
  - `BaseConfig.SWIFTHYRE_ENV` (`'development'` default), `DATABASE_URL`, `S3_ENDPOINT_URL`, `S3_REGION` (`'us-east-1'` default), `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`
  - `create_app()` enforces non-default `SECRET_KEY` (`RuntimeError`), sets `SESSION_COOKIE_SECURE=True`, `SESSION_COOKIE_HTTPONLY=True`, `SESSION_COOKIE_SAMESITE='Lax'`, and wraps `app.wsgi_app` in `ProxyFix(..., x_for=1, x_proto=1, x_host=1)` when `SWIFTHYRE_ENV == 'production'` and not `TESTING`.

- [ ] **Step 1: Write failing tests in `backend/tests/test_production_config.py`**

Test:
1. `create_app({'SWIFTHYRE_ENV': 'production', 'TESTING': False, 'SECRET_KEY': 'dev-secret-key'})` raises `RuntimeError`.
2. `create_app({'SWIFTHYRE_ENV': 'production', 'TESTING': False, 'SECRET_KEY': 'prod-strong-secret', 'SWIFTHYRE_DATA_PATH': ':memory:'})` sets `SESSION_COOKIE_SECURE is True`, `SESSION_COOKIE_HTTPONLY is True`, `SESSION_COOKIE_SAMESITE == 'Lax'`, and wraps `app.wsgi_app` with `ProxyFix`.
3. Default `BaseConfig` exposes `SWIFTHYRE_ENV == 'development'`, `DATABASE_URL == ''`, `S3_BUCKET == ''`, `S3_REGION == 'us-east-1'`.

- [ ] **Step 2: Run test to verify it fails**
Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/test_production_config.py -q`

- [ ] **Step 3: Update `pyproject.toml`, `config.py`, `.env.example`, and `__init__.py`**
- Add `"psycopg[binary]>=3.2.0"` and `"boto3>=1.35.0"` to `backend/pyproject.toml` dependencies.
- Add `SWIFTHYRE_ENV`, `DATABASE_URL`, `S3_ENDPOINT_URL`, `S3_REGION`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` to `BaseConfig` and `.env.example`.
- Add production hardening block to `create_app()` in `backend/src/swifthire/__init__.py`.

- [ ] **Step 4: Run tests to verify they pass**
Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/test_production_config.py tests/test_health.py -q`

---

### Task 2: Supabase S3 Storage (`S3CVStorage` & `build_file_storage`)

**Files:**
- Modify: `backend/src/swifthire/storage/base.py`
- Create: `backend/src/swifthire/storage/s3.py`
- Modify: `backend/src/swifthire/storage/__init__.py`
- Modify: `backend/src/swifthire/applications/service.py:17-20`
- Modify: `backend/src/swifthire/applications/documents.py:34-37`
- Test: `backend/tests/test_s3_storage.py`

**Interfaces:**
- Consumes: `BaseConfig.S3_*` from Task 1; `StorageError`, `StoredObject`, `CVStorage` from `storage/base.py`.
- Produces:
  - `CVStorage.read(self, object_key: str) -> bytes | None` and `CVStorage.delete(self, object_key: str) -> None`
  - `S3CVStorage(bucket: str, endpoint_url: str, access_key_id: str, secret_access_key: str, region: str = 'us-east-1', prefix: str = '', client=None)`
  - `build_file_storage(config: Mapping[str, Any], local_path: str, prefix: str = '', legacy_objects: dict | None = None) -> CVStorage`

- [ ] **Step 1: Write failing tests in `backend/tests/test_s3_storage.py`**
Test with a fake S3 client (`put_object`, `get_object`, `delete_object`):
1. `S3CVStorage.save()` validates empty file (`StorageError`), non-PDF content type (`StorageError`), `> 10 MiB` (`StorageError`), and valid PDF (stores under `cv/<uuid>.pdf`, returns `StoredObject`).
2. `S3CVStorage.read()` returns bytes for existing key, returns `None` on `NoSuchKey` `ClientError`, and raises `StorageError` on `AccessDenied` / unexpected error.
3. `S3CVStorage.delete()` calls `delete_object` and wraps `ClientError` in `StorageError`.
4. `build_file_storage()` returns `LocalFileStorage` when `S3_BUCKET` is empty, raises `StorageError` when `S3_BUCKET` is set with missing `S3_ENDPOINT_URL`/`S3_ACCESS_KEY_ID`/`S3_SECRET_ACCESS_KEY`, and returns `S3CVStorage` when all S3 settings are provided.

- [ ] **Step 2: Run test to verify it fails**
Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/test_s3_storage.py -q`

- [ ] **Step 3: Implement `storage/base.py`, `storage/s3.py`, `storage/__init__.py`, and wire `applications/service.py` & `applications/documents.py`**
- Update `CVStorage` in `storage/base.py` to declare `read` and `delete`.
- Implement `S3CVStorage` in `storage/s3.py` (lazy `boto3.client('s3', ...)` creation when `client is None`, same PDF validation as `LocalFileStorage`).
- Implement `build_file_storage` in `storage/__init__.py` and call it from `ApplicationService.__init__` (`prefix='cv/'`) and `ApplicantDocumentService.__init__` (`prefix='documents/'`).

- [ ] **Step 4: Run tests to verify they pass**
Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/test_s3_storage.py -q`

---

### Task 3: PostgreSQL `PostgresStateStore` & `PostgresScreeningQueue`

**Files:**
- Modify: `backend/src/swifthire/persistence.py` (extract/expose `_decompose` / `_compose` helpers if needed)
- Create: `backend/src/swifthire/postgres_persistence.py`
- Test: `backend/tests/test_postgres_persistence.py`

**Interfaces:**
- Consumes: `StateConflict`, `_decompose`, `_compose` from `persistence.py`.
- Produces:
  - `PostgresStateStore(dsn: str, connect_fn=None)` implementing `load(name)`, `save(name, value)`, `save_many(updates)`, `backup_to(destination)`
  - `PostgresScreeningQueue(dsn: str, connect_fn=None)` implementing `enqueue(job_id, application_id)`, `claim_next(stale_after_minutes=15)`, `finish(item_id, result)`, `fail(item_id, error, retry=False, result=None)`, `completed_results(job_id=None)`

- [ ] **Step 1: Write failing unit tests in `backend/tests/test_postgres_persistence.py`**
Using a lightweight fake `psycopg` connection/cursor in tests (recording SQL + params and simulating rows):
1. `PostgresStateStore` initializes `schema_migrations`, `service_collections`, `service_records` tables, decomposes and recomposes dict/list namespaces identically to `StateStore.load` / `save_many`.
2. `PostgresStateStore.save_many` detects concurrent modification (`StateConflict`) and rolls back the transaction.
3. `PostgresScreeningQueue.enqueue`, `claim_next` (issues `FOR UPDATE SKIP LOCKED`), `finish`, `fail`, and `completed_results` return dicts matching `ScreeningQueue`.

- [ ] **Step 2: Run test to verify it fails**
Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/test_postgres_persistence.py -q`

- [ ] **Step 3: Implement `PostgresStateStore` and `PostgresScreeningQueue` in `backend/src/swifthire/postgres_persistence.py`**
Reuse `StateStore._decompose` and `StateStore._compose` (or module-level helpers in `persistence.py`) so SQLite and Postgres share the exact collection/record decomposition rules.

- [ ] **Step 4: Run tests to verify they pass**
Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/test_postgres_persistence.py tests/test_persistence.py -q`

---

### Task 4: App & Screening Worker Wiring for `DATABASE_URL` + Cross-Process Cache Freshness

**Files:**
- Modify: `backend/src/swifthire/__init__.py`
- Modify: `backend/src/swifthire/screening/worker.py`
- Test: `backend/tests/test_postgres_app_wiring.py`

**Interfaces:**
- Consumes: `PostgresStateStore`, `PostgresScreeningQueue` from Task 3; `BaseConfig.DATABASE_URL` from Task 1.
- Produces:
  - `create_app()` selects `PostgresStateStore` + `PostgresScreeningQueue` when `app.config.get('DATABASE_URL')` is non-empty, and registers a `teardown_appcontext` hook that pops `*_service` keys from `app.extensions` when using Postgres.
  - `screening/worker.py` clears `*_service` keys from `app.extensions` at the start of `process_one(app)` when `app.config.get('DATABASE_URL')` is set.

- [ ] **Step 1: Write failing tests in `backend/tests/test_postgres_app_wiring.py`**
Test (with monkeypatched `PostgresStateStore` / `PostgresScreeningQueue` or fake `connect_fn`):
1. `create_app({'DATABASE_URL': 'postgresql://user:pass@localhost/db', 'TESTING': True})` initializes `PostgresStateStore` and `PostgresScreeningQueue` in `app.extensions` (not SQLite `StateStore`), and clears `*_service` keys on `app_context` teardown.
2. `worker.process_one(app)` clears stale `application_service` / `job_service` from `app.extensions` when `DATABASE_URL` is configured so newly added records are visible.

- [ ] **Step 2: Run test to verify it fails**
Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/test_postgres_app_wiring.py -q`

- [ ] **Step 3: Update `backend/src/swifthire/__init__.py` and `backend/src/swifthire/screening/worker.py`**

- [ ] **Step 4: Run tests to verify they pass**
Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/test_production_config.py tests/test_s3_storage.py tests/test_postgres_persistence.py tests/test_postgres_app_wiring.py tests/test_persistence.py -q`

---

## Self-Review

1. **Spec coverage:** Production Flask hardening (Task 1), `S3CVStorage` + `build_file_storage` wired into `ApplicationService` and `ApplicantDocumentService` (Task 2), `PostgresStateStore` + `PostgresScreeningQueue` matching `StateStore` / `ScreeningQueue` contracts (Task 3), and `create_app()` + `worker.py` Postgres selection and cross-process cache clearing (Task 4) are all covered.
2. **Type/name consistency:** `StateConflict`, `backup_to`, `build_file_storage`, `S3CVStorage`, `PostgresStateStore`, `PostgresScreeningQueue` match across all tasks and the spec.
3. **Review Focus coverage:** All 5 edge cases have explicit tests in Tasks 1–4.
