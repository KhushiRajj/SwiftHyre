# Supabase PostgreSQL, S3 Storage, and Production Hardening Design

## Intent & Why

SwiftHyre currently runs on local SQLite (`service_records` + `screening_jobs`) and local filesystem directories (`LocalFileStorage`), which works for single-machine development (`run.bat`) but cannot scale across multiple web/worker processes or survive ephemeral container filesystems in production.

This design adds **Supabase PostgreSQL** (`DATABASE_URL`) and **Supabase S3-compatible Storage** (`S3_ENDPOINT_URL` / `S3_BUCKET`) behind SwiftHyre’s existing `StateStore`, `ScreeningQueue`, and `CVStorage` interfaces—while keeping **SQLite + local disk** as the zero-config default for local development and tests.

## Goals, Non-Goals, and Anti-Goals

### Goals
- Support **Supabase PostgreSQL** via `DATABASE_URL` (`postgresql://...`) using `psycopg[binary]>=3.2.0`:
  - `PostgresStateStore` implementing the exact `StateStore` contract in `persistence.py` (`load`, `save`, `save_many`, `backup_to`, and `StateConflict` on optimistic snapshot/row mismatch).
  - `PostgresScreeningQueue` implementing the `ScreeningQueue` contract (`enqueue`, `claim_next`, `finish`, `fail`, `completed_results`) using `SELECT ... FOR UPDATE SKIP LOCKED` for safe multi-worker claiming.
  - *(Design Call — Cross-Process Freshness)* When `DATABASE_URL` is set, clear cached `*_service` singletons from `app.extensions` on `teardown_appcontext` (and at the start of each `process_one(app)` in `screening/worker.py`) so web workers and background screening workers always read fresh state from Postgres instead of stale process-lifetime caches.
- Support **Supabase S3-compatible Storage** (`S3CVStorage` using `boto3`) when `S3_BUCKET` and `S3_ENDPOINT_URL` are configured:
  - Store private CVs under `cv/` and applicant documents under `documents/` in a private Supabase Storage bucket.
  - Enforce the same PDF validation (non-empty, PDF MIME check, 10 MiB max size) as `LocalFileStorage`.
- Add **production Flask hardening** when `SWIFTHYRE_ENV=production`:
  - Require a non-default `SECRET_KEY` (fail startup if unset or `'dev-secret-key'`).
  - Enable `ProxyFix` (for reverse-proxy HTTPS headers), `SESSION_COOKIE_SECURE=True`, `SESSION_COOKIE_HTTPONLY=True`, and `SESSION_COOKIE_SAMESITE='Lax'`.
- Keep local SQLite + `LocalFileStorage` as the default when `DATABASE_URL` / `S3_BUCKET` are unset, so `run.bat` and all existing unit/integration tests work without external services.

### Non-Goals
- Rewriting the 9 domain services (`auth`, `jobs`, `applications`, `assessments`, `coding`, `interviews`, `hr_rounds`, `workflow`, `notifications`) to normalized relational tables in this phase (that remains a separate follow-up).
- Changing local `run.bat` workflows or requiring Docker/Supabase to run unit tests.
- Exposing Supabase bucket URLs or signed public URLs to candidates/recruiters (downloads continue to stream through authenticated Flask endpoints).

### Anti-Goals
- Falling back silently from Supabase Postgres/S3 to local SQLite/disk if `DATABASE_URL` or `S3_BUCKET` is configured and unreachable.
- Logging `DATABASE_URL` passwords or S3/Supabase secret keys in errors or health checks.
- Leaving `SECRET_KEY='dev-secret-key'` active in `SWIFTHYRE_ENV=production`.

## Constraints

- **Stack:** Python 3.11+, Flask 3, `psycopg[binary]>=3.2.0` (with `psycopg_pool` or per-operation transactional connections), `boto3>=1.35.0`, `werkzeug.middleware.proxy_fix.ProxyFix`.
- **Persistence parity:** `PostgresStateStore` must match the actual `StateStore` (`backend/src/swifthire/persistence.py`) contract: `load`, `save`, `save_many`, `backup_to`, and raising `StateConflict` (caught by `__init__.py` to return HTTP `409`).
- **Storage parity:** `S3CVStorage` must implement `save`, `read`, and `delete` (updating `CVStorage` in `storage/base.py` to include `read` and `delete`), matching `LocalFileStorage` validation (`StorageError` on empty, non-PDF, or `> 10 MiB` files).
- **Testability:** Unit/integration tests must run in CI/sandbox without a live Supabase account using mocked/fake `psycopg` connections and fake `boto3` S3 clients.

## Approaches Considered

1. **Approach 1 (Selected): Dual-Backend `PostgresStateStore` + `S3CVStorage` Behind Existing Interfaces**
   - Implement Postgres and S3 adapters behind `StateStore`, `ScreeningQueue`, and `CVStorage`, selected via env config.
   - *Why chosen:* Minimal blast radius across the 9 domain services, zero disruption to local SQLite dev, and enables multi-worker Postgres + private Supabase S3 immediately.
2. **Approach 2: Full Normalized Relational Schema Now**
   - Rewrite all 9 services and tests to SQL tables + foreign keys at once.
   - *Trade-off:* High regression risk and huge scope before first production deployment.
3. **Approach 3: Supabase S3 Only + SQLite Volume**
   - Only move files to S3 while keeping SQLite in production.
   - *Trade-off:* Blocks multi-worker scaling and managed Supabase Postgres backups.

## Architecture & Components

### 1. Configuration (`backend/src/swifthire/config.py`, `backend/pyproject.toml`, `.env.example`)
Add dependencies to `pyproject.toml`: `psycopg[binary]>=3.2.0`, `boto3>=1.35.0`.
Add settings to `BaseConfig`:
- `SWIFTHYRE_ENV`: `'development'` (default) or `'production'`.
- `DATABASE_URL`: PostgreSQL connection string (empty by default → uses SQLite `SWIFTHYRE_DATA_PATH`).
- `S3_ENDPOINT_URL`: Supabase S3 endpoint (e.g., `https://<project-ref>.supabase.co/storage/v1/s3`).
- `S3_REGION`: Region (default `'us-east-1'`).
- `S3_BUCKET`: Private bucket name (empty by default → uses `LocalFileStorage`).
- `S3_ACCESS_KEY_ID` & `S3_SECRET_ACCESS_KEY`: Supabase S3 credentials.

### 2. PostgreSQL StateStore & ScreeningQueue (`backend/src/swifthire/postgres_persistence.py`)
- **`PostgresStateStore(dsn: str, connect_fn=None)`:**
  - Initializes `schema_migrations`, `service_collections`, and `service_records` (with `PRIMARY KEY (namespace, collection, record_key)` and unique partial index on `(namespace, collection, unique_value) WHERE unique_value IS NOT NULL`) using `TEXT` JSON payload + `ordinal` integer.
  - *(Design Call — StateStore Contract)* Conforms to the existing `StateStore` in `persistence.py` (using `(payload, ordinal)` snapshot diffing, `StateConflict`, and `backup_to(destination)` which exports a JSON snapshot or raises `NotImplementedError` if not supported), sharing `_decompose` / `_compose` helpers from `persistence.py` without migrating SQLite’s schema.
  - Uses `BEGIN` transactions with row-level conflict checks in `save_many`, raising `StateConflict` on concurrent mismatch.
- **`PostgresScreeningQueue(dsn: str, connect_fn=None)`:**
  - Initializes `screening_jobs` table and `(status, created_at)` index.
  - `claim_next(stale_after_minutes=15)` recovers stale `'processing'` rows and claims the next `'queued'` row using `SELECT ... FROM screening_jobs WHERE status = 'queued' ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT 1`.
- **Factory selection & cache freshness (`backend/src/swifthire/__init__.py` & `screening/worker.py`):**
  - If `app.config.get('DATABASE_URL')` is set, use `PostgresStateStore` and `PostgresScreeningQueue`; otherwise use SQLite `StateStore` and `ScreeningQueue`.
  - When `DATABASE_URL` is set, register a `teardown_appcontext` hook in `create_app()` (and clear `*_service` keys in `worker.py`'s `process_one(app)`) so each request and worker job loads fresh state from Postgres.

### 3. Supabase S3 Storage (`backend/src/swifthire/storage/s3.py`, `storage/__init__.py`, `storage/base.py`)
- **`S3CVStorage(bucket: str, endpoint_url: str, access_key_id: str, secret_access_key: str, region: str = 'us-east-1', prefix: str = '', client=None)`:**
  - *(Design Call — Validation & Legacy Objects)* Validates PDF bytes identically to `LocalFileStorage` (non-empty, `<= 10 MiB`, PDF MIME type), raising `StorageError` on invalid input. Does not migrate `legacy_objects` on startup (that remains local-SQLite-only).
  - Generates `object_key = f'{prefix}{uuid4()}.pdf'` (where `prefix` is `'cv/'` for CVs and `'documents/'` for applicant documents).
  - Calls `client.put_object(Bucket=..., Key=object_key, Body=data, ContentType='application/pdf')` (`save`), `client.get_object(...)` (`read`, returning `None` on `NoSuchKey`), and `client.delete_object(...)` (`delete`). Wraps `ClientError`/transport errors in `StorageError`.
- **`build_file_storage(config, local_path: str, prefix: str = '', legacy_objects=None)` in `storage/__init__.py`:**
  - If `config.get('S3_BUCKET')` is set: requires `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` (raises `StorageError` if incomplete) and returns `S3CVStorage(...)`.
  - Otherwise returns `LocalFileStorage(local_path, legacy_objects=legacy_objects)`.
- Update `ApplicationService` (`applications/service.py`) and `ApplicantDocumentService` (`applications/documents.py`) to use `build_file_storage(...)`.

### 4. Production Flask Hardening (`backend/src/swifthire/__init__.py`)
- When `SWIFTHYRE_ENV == 'production'` (and not `TESTING`):
  - Raise `RuntimeError` if `SECRET_KEY` is missing or equals `'dev-secret-key'`.
  - Set `SESSION_COOKIE_SECURE = True`, `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = 'Lax'`.
  - Wrap `app.wsgi_app` with `ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)`.

## Left to the Builder

- Exact SQL DDL types (`TEXT` vs `JSONB`, `TIMESTAMPTZ` vs `TEXT` ISO timestamps) as long as `StateStore` / `ScreeningQueue` return identical Python dicts/strings.
- Comprehensive unit tests with fake `psycopg` and fake `boto3` clients in `backend/tests/test_postgres_persistence.py` and `backend/tests/test_s3_storage.py`, plus production `SECRET_KEY` / cookie config tests.
