# SwiftHyre End-to-End Recruiting Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a runnable recruiting prototype where recruiters verify email, sign in, publish jobs, review Groq-scored CV applications, and explicitly email selected candidates.

**Architecture:** Keep Flask and React/Vite, replace the in-memory system of record with repositories backed by SQLite, and persist screening work for a separate worker process. Use Resend for verification and recruiter-approved outreach, Groq for validated screening, and private local file storage for uploaded PDFs. Preserve and persist the existing assessment, coding, and workflow behavior.

**Tech Stack:** Python 3.11+, Flask, stdlib `sqlite3`, `pypdf`, Resend HTTP integration, Groq OpenAI-compatible HTTP API, React 18, TypeScript, Vite, Tailwind CSS, Vitest, pytest.

**Spec:** `docs/superpowers/specs/2026-11-01-full-recruiting-workflow-design.md`

## Global Constraints

- SQLite only; use a persistent file under the Flask instance directory, not `:memory:`.
- Require real Resend and Groq configuration for provider-backed flows; never report successful sends or fabricated scores.
- Configure Groq with server-side `GROQ_API_KEY` and required `GROQ_MODEL`; use `https://api.groq.com/openai/v1`.
- CV files stay outside the public web root. Do not return private file paths in public API responses.
- Require the applicant's acknowledgement that CV text is analyzed by Groq and the recruiter makes the final decision.
- AI matching is advisory only; no automatic rejection or candidate outreach.
- Preserve existing online assessment invitations, coding assessments, recruiter decisions, reporting, and their public routes.
- Keep provider credentials backend-only; tests use fakes and never call external services.
- Retain the approved minimal dark, responsive recruiter dashboard and public application visual direction.

## Review Focus

- **Invalid, expired, or reused verification token:** must not verify/log in the account; test in Task 2.
- **Resend failure or missing credentials:** registration/outreach must show provider failure and must not claim sent; test in Tasks 2 and 7.
- **Bad, encrypted, empty, or oversized PDF and missing consent:** reject before queuing/sending CV text; test in Tasks 4 and 5.
- **Groq timeout, malformed JSON, or invalid score/criteria:** persist a retryable failure, never a fake score; test in Task 5.
- **Worker restart or duplicate claim:** queued work must remain durable and a completed job must not be scored twice; test in Task 5.

---

### Task 1: Add SQLite schema and repository foundation

**Files:**
- Create: `backend/src/swifthire/database.py`
- Create: `backend/src/swifthire/schema.sql`
- Modify: `backend/src/swifthire/config.py`
- Modify: `backend/src/swifthire/__init__.py`
- Modify: `backend/tests/test_health.py`
- Create: `backend/tests/test_database.py`

**Interfaces:**
- `Database(path: str)` exposes `connect()`, `initialize()`, and transaction-scoped repository operations using Python's `sqlite3`.
- `get_database() -> Database` resolves the Flask extension.
- `DATABASE_PATH` config defaults to `<instance_path>/swifthire.sqlite3`; tests can set a temporary file path.
- `schema.sql` creates recruiters, verification tokens, jobs, applications, screening jobs, screening results, workflow decisions, assessments/questions, coding challenges/test cases/submissions, outbound email deliveries, and schema version metadata with foreign keys and useful uniqueness constraints.

- [ ] **Step 1: Write failing persistence tests** in `backend/tests/test_database.py` named `test_database_initializes_schema_once`, `test_database_enforces_foreign_keys_and_unique_emails`, and `test_database_uses_configured_file_path`; assert tables exist after repeated initialization, duplicates fail, and the configured file is created.
- [ ] **Step 2: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/test_database.py -q`**; expect failures because database setup does not exist.
- [ ] **Step 3: Implement `Database` and schema initialization** in `database.py` and `schema.sql`. Enable SQLite foreign keys for every connection, use explicit commits/rollbacks, and create the instance directory before initialization.
- [ ] **Step 4: Initialize the database in `create_app()`** after config overrides are applied; expose it as `app.extensions['database']`.
- [ ] **Step 5: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/test_database.py tests/test_health.py -q`**; expect all tests to pass.

### Task 2: Persist recruiter accounts and require Resend verification

**Files:**
- Modify: `backend/src/swifthire/auth/models.py`
- Modify: `backend/src/swifthire/auth/service.py`
- Modify: `backend/src/swifthire/auth/routes.py`
- Modify: `backend/src/swifthire/config.py`
- Modify: `backend/tests/auth/test_auth_routes.py`
- Create: `backend/tests/helpers.py`
- Modify: `backend/tests/jobs/test_job_routes.py`
- Modify: `backend/tests/applications/test_submission.py`
- Modify: `backend/tests/applications/test_review.py`
- Modify: `backend/tests/workflow/test_decisions.py`
- Modify: `backend/tests/assessments/test_online_assessment.py`
- Modify: `backend/tests/reporting/test_dashboard_api.py`
- Modify: `backend/tests/coding/test_execution.py`
- Modify: `backend/tests/coding/test_challenges.py`
- Modify: `backend/tests/notifications/test_resend.py`
- Modify: `frontend/src/features/auth/AuthPage.tsx`
- Modify: `frontend/src/features/auth/AuthPage.test.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/App.test.tsx`

**Interfaces:**
- `RecruiterService(database: Database)` implements `create_pending_recruiter(name, email, password)`, `get_by_email(email)`, `get_by_id(recruiter_id)`, `issue_verification_token(recruiter_id)`, `verify_email(token)`, and `authenticate(email, password)`.
- `POST /api/auth/register` returns `202 {"status":"verification_pending"}` only if Resend accepts the verification message; otherwise return a non-2xx error and persist no active session.
- `POST /api/auth/verify` accepts `{"token": string}` and returns the verified public user once for a valid unexpired token.
- `POST /api/auth/resend-verification` accepts `{"email": string}` and sends only for an unverified existing account; response must not disclose account existence.
- `POST /api/auth/login` returns `403 {"error":"email verification required"}` for unverified accounts; verified success sets session. `/api/auth/me` and logout retain current shapes.
- Verification links use `${FRONTEND_BASE_URL}/auth/verify?token=...`; token storage is digest-only, expiry is bounded, and tokens are single-use.
- Frontend registration shows a pending-verification message; login success navigates to `/recruiter/jobs`; `/auth/verify` consumes the URL token and presents a useful success/failure state.

- [ ] **Step 1: Add failing backend tests** named `test_registration_requires_resend_acceptance`, `test_verification_token_is_single_use_and_expires`, `test_unverified_recruiter_cannot_login`, and `test_verified_recruiter_persists_across_app_instances`; fake Resend, assert no session before verification, token link/expiry behavior, and identity after a second app uses the same database file.
- [ ] **Step 2: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/auth/test_auth_routes.py -q`**; expect registration and persistence tests to fail against the current immediate-session in-memory implementation.
- [ ] **Step 3: Add reusable backend test helpers** in `backend/tests/helpers.py` that install a fake sender and register/verify an account by consuming the token in the captured verification URL; migrate existing registration setup in the listed tests to the helper so existing authenticated workflows continue to test signed-in behavior.
- [ ] **Step 4: Implement persistent recruiter and token operations** in `auth/service.py`, storing salted password hashes and only token digests; invalidate consumed/expired tokens.
- [ ] **Step 5: Wire registration, verification, resend, and verified-login routes** in `auth/routes.py` to `email_sender`; use a cryptographically random token and avoid success responses when provider configuration is absent or Resend fails.
- [ ] **Step 6: Add frontend verification and navigation behavior** in `App.tsx` and `AuthPage.tsx`; surface API failures, do not set registration success before the API response, and navigate only after a successful login response.
- [ ] **Step 7: Add frontend tests** named `shows_verification_pending_after_registration`, `redirects_to_recruiter_jobs_after_login`, and `verifies_email_from_link_token`; assert pending text, pathname after login, and verification API request.
- [ ] **Step 8: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/auth tests/notifications tests/jobs tests/applications tests/workflow tests/assessments tests/reporting tests/coding -q` and `cd frontend; npm test -- --run src/features/auth/AuthPage.test.tsx src/App.test.tsx`; expect all tests to pass.**

### Task 3: Persist jobs and build recruiter job publishing/sharing flow

**Files:**
- Modify: `backend/src/swifthire/jobs/service.py`
- Modify: `backend/src/swifthire/jobs/routes.py`
- Modify: `backend/tests/jobs/test_job_routes.py`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/features/jobs/JobEditor.tsx`
- Modify: `frontend/src/features/jobs/JobListPage.tsx`
- Modify: `frontend/src/features/jobs/JobPages.test.tsx`

**Interfaces:**
- `JobService(database: Database)` persists `create_job`, `list_for_recruiter`, `get_by_id`, `get_by_slug`, and `update_job` while retaining `Job` values and existing route response shapes.
- `POST /api/recruiter/jobs` creates a draft by default; `PATCH` publishes/closes and updates threshold/stage configuration.
- Public job listing remains `GET /api/public/jobs/<slug>` and returns only published jobs.
- Recruiter route `/recruiter/jobs/new` shows the job editor; successful save navigates to the job list.
- Each job list card shows draft/published state, public share URL for published roles, and results link.
- `JobEditor` accepts `onSave(job: JobInput) -> Promise<void>` and no longer silently stops after validating fields.

- [ ] **Step 1: Write failing route tests** named `test_jobs_persist_across_app_instances`, `test_unverified_session_cannot_create_job`, and `test_job_slug_is_unique_and_public_endpoint_only_returns_published_jobs`; assert persistent IDs/status/ownership and stable unique slugs.
- [ ] **Step 2: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/jobs/test_job_routes.py -q`**; expect persistence and verified-session cases to fail.
- [ ] **Step 3: Implement database-backed job service** in `jobs/service.py`; preserve ownership checks, threshold normalization, stage ordering, and existing JSON fields.
- [ ] **Step 4: Add failing UI tests** named `creates_and_publishes_job_from_editor` and `shows_copyable_public_url_for_published_job`; assert editor sends API payload and list renders the application URL.
- [ ] **Step 5: Wire `/recruiter/jobs/new`, save/publish controls, and listing/share UI** in `App.tsx`, `JobEditor.tsx`, and `JobListPage.tsx`; use existing `requestJson` and surface API errors.
- [ ] **Step 6: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/jobs/test_job_routes.py -q` and `cd frontend; npm test -- --run src/features/jobs/JobPages.test.tsx`; expect all tests to pass.**

### Task 4: Persist application uploads privately and queue screening

**Files:**
- Create: `backend/src/swifthire/storage/local.py`
- Modify: `backend/src/swifthire/applications/models.py`
- Modify: `backend/src/swifthire/applications/service.py`
- Modify: `backend/src/swifthire/applications/routes.py`
- Modify: `backend/src/swifthire/config.py`
- Modify: `backend/tests/applications/test_submission.py`
- Modify: `frontend/src/features/applications/ApplicationForm.tsx`
- Modify: `frontend/src/features/applications/ApplicationForm.test.tsx`
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- `LocalFileStorage(upload_directory: str)` implements `save(file, content_type) -> StoredObject` and `open(object_key) -> BinaryIO`; generated keys are opaque UUIDs and files are stored outside static/public paths.
- `ApplicationService(database: Database, storage: LocalFileStorage)` persists applications and provides `get_by_id`, `list_for_job`, and `create_application(...)`.
- Public submit requires multipart `name`, `email`, `cv`, and `ai_screening_consent=true`; successful response is `202` with application ID and `screening_status: "queued"`.
- `GET /api/public/jobs/<slug>` supplies the job details for a public route `/jobs/<slug>`; application UI reports queue status.
- CV validation retains PDF-only, non-empty, and 10 MiB limit; reject missing disclosure before storing or queuing.

- [ ] **Step 1: Add failing application tests** named `test_application_and_cv_metadata_persist_across_app_instances`, `test_application_requires_ai_disclosure`, `test_invalid_pdf_is_rejected_before_queueing`, and `test_private_cv_download_is_not_exposed_in_public_response`; assert only metadata is public and the screening job is queued once.
- [ ] **Step 2: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/applications/test_submission.py -q`**; expect new persistence, consent, and response-shape assertions to fail.
- [ ] **Step 3: Implement `LocalFileStorage` and SQLite-backed application creation**; store the private file and insert application plus queued screening job transactionally, cleaning up a file if database insertion fails.
- [ ] **Step 4: Update application route validation and queued response**; enforce consent and preserve existing PDF/size validation and errors.
- [ ] **Step 5: Add frontend tests** named `submits_application_and_disclosure_to_public_api` and `shows_screening_queued_state`; assert multipart payload, consent requirement, loading/error handling, and successful queued status.
- [ ] **Step 6: Wire the `/jobs/:slug` public job and application routes** in `App.tsx`; replace the placeholder timer in `ApplicationForm.tsx` with the real API submission and required disclosure checkbox.
- [ ] **Step 7: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/applications/test_submission.py -q` and `cd frontend; npm test -- --run src/features/applications/ApplicationForm.test.tsx`; expect all tests to pass.**

### Task 5: Implement Groq screening, durable worker, and retry

**Files:**
- Create: `backend/src/swifthire/ai/groq_provider.py`
- Modify: `backend/src/swifthire/config.py`
- Modify: `backend/src/swifthire/screening/extractor.py`
- Modify: `backend/src/swifthire/screening/matcher.py`
- Modify: `backend/src/swifthire/screening/schemas.py`
- Create: `backend/src/swifthire/screening/queue.py`
- Create: `backend/src/swifthire/screening/worker.py`
- Modify: `backend/pyproject.toml`
- Create: `backend/tests/screening/test_groq_provider.py`
- Modify: `backend/tests/screening/test_screening.py`
- Create: `backend/tests/screening/test_worker.py`

**Interfaces:**
- `GroqProvider(api_key: str, model: str, timeout_seconds: float = 30.0).complete(*, job_description: str, resume_text: str) -> dict` calls `https://api.groq.com/openai/v1/chat/completions` with bearer auth and JSON mode; no credential means a clear configuration error.
- `ResumeExtractor.extract(pdf_bytes: bytes) -> str` uses `pypdf` and raises `ExtractionError` for empty, encrypted, or unreadable files.
- `ResumeMatcher(provider: AIProvider).match(job_description: str, resume_text: str) -> MatchResult` validates score 0–100, summary, criterion fields, and evidence; provider failures yield `screening_failed` with no score.
- `ScreeningQueue(database: Database)` implements `claim_next(worker_id)`, `complete(job_id, result)`, `fail(job_id, safe_error)`, and `retry(application_id)` with transaction-safe claims, bounded retries, and stale-claim recovery.
- `python -m swifthire.screening.worker` creates the Flask app/database and processes queued work; it reads `DATABASE_PATH`, `GROQ_API_KEY`, and `GROQ_MODEL`.

- [ ] **Step 1: Write failing provider tests** named `test_groq_provider_sends_only_job_and_resume_context`, `test_groq_provider_requires_key_and_model`, `test_groq_provider_rejects_malformed_or_invalid_results`, and `test_provider_timeout_produces_failure_without_score`; fake HTTP transport, inspect endpoint/auth/body, and assert schema checks.
- [ ] **Step 2: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/screening/test_groq_provider.py tests/screening/test_screening.py -q`**; expect missing provider and extraction behavior failures.
- [ ] **Step 3: Add `pypdf` and implement extraction plus `GroqProvider`**; use bounded request timeouts, no resume/job text in logs, explicit API/configuration errors, and strict JSON parsing.
- [ ] **Step 4: Implement queue claim/complete/fail/retry operations**; claim atomically, persist status/result/error, and make processing idempotent.
- [ ] **Step 5: Add failing worker tests** named `test_worker_completes_queued_screening_once`, `test_worker_failure_is_retryable`, and `test_worker_recovers_stale_claim_after_restart`; use fake extractor/provider and temporary SQLite DB.
- [ ] **Step 6: Implement worker loop and command entry point** in `screening/worker.py`; provide bounded polling and orderly shutdown, and retry only according to the persisted retry policy.
- [ ] **Step 7: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/screening -q`; expect provider, extraction, queue, and worker tests to pass.**

### Task 6: Persist workflow decisions and online assessments

**Files:**
- Modify: `backend/src/swifthire/workflow/service.py`
- Modify: `backend/src/swifthire/assessments/service.py`
- Modify: `backend/src/swifthire/assessments/models.py`
- Modify: `backend/tests/workflow/test_decisions.py`
- Modify: `backend/tests/assessments/test_online_assessment.py`
- Modify: `backend/tests/reporting/test_dashboard_api.py`

**Interfaces:**
- `WorkflowService(database: Database)` keeps the existing `decide`, `list_decisions_for_application`, and `get_existing_decision` signatures and idempotency/ownership semantics.
- `AssessmentService(database: Database)` keeps existing invitation, token lookup, submission, and reporting methods; question choices, answer keys, token status, scores, and delivery state survive process restarts.
- `CodingChallengeService(database: Database, runner: RunnerProvider | None = None)` keeps existing challenge/submission methods and execution/scoring behavior; challenges, public/private cases, and submission state survive process restarts.
- Persist assessment tokens as digests where possible; routes continue accepting raw candidate tokens and never expose answer keys before submission.
- Existing tests that directly mutate service instances must use service methods or database-backed fixture setup, not rely on private in-memory dictionaries.

- [ ] **Step 1: Add failing restart tests** named `test_workflow_decision_history_persists`, `test_assessment_token_and_submission_persist`, and `test_duplicate_assessment_invitation_remains_blocked_after_restart`; assert prior idempotency and answer secrecy.
- [ ] **Step 2: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/workflow/test_decisions.py tests/assessments/test_online_assessment.py -q`**; expect new restart cases to fail.
- [ ] **Step 3: Add failing coding persistence tests** named `test_coding_challenge_and_private_cases_persist`, `test_submission_status_persists`, and `test_public_challenge_response_never_includes_private_cases`.
- [ ] **Step 4: Replace in-memory decision and assessment maps with database-backed reads/writes** while retaining current public service method signatures and route shapes.
- [ ] **Step 5: Replace in-memory coding challenge and submission maps with database-backed reads/writes** while preserving provider execution, idempotency, privacy, and score contracts.
- [ ] **Step 6: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/workflow/test_decisions.py tests/assessments/test_online_assessment.py tests/coding -q`; expect all persistence and compatibility tests to pass.**

### Task 7: Recruiter dashboard screening review and approved outreach

**Files:**
- Modify: `backend/src/swifthire/reporting/service.py`
- Modify: `backend/src/swifthire/reporting/routes.py`
- Create: `backend/src/swifthire/notifications/outreach.py`
- Modify: `backend/src/swifthire/__init__.py`
- Create: `backend/tests/reporting/test_screening_and_outreach.py`
- Modify: `frontend/src/features/reporting/RecruiterDashboard.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboardPage.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboard.test.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboardPage.test.tsx`

**Interfaces:**
- Dashboard candidates include `match_result.state`, nullable `score`, `criteria`, `summary`, `recommended` (score meets the job threshold), and `screening_error` only for safe retry guidance.
- `POST /api/recruiter/jobs/<job_id>/applications/<application_id>/screening/retry` is recruiter/job scoped and only retries failed screening.
- `POST /api/recruiter/jobs/<job_id>/applications/<application_id>/outreach` is recruiter/job scoped and calls Resend with a role-specific message; persist attempts and delivery status, and never mark sent on a provider failure.
- `POST /api/recruiter/jobs/<job_id>/applications/<application_id>/invite` remains a separate existing assessment-invitation action.
- `RecruiterDashboardPage` exposes callbacks `onRetryScreening(applicationId)` and `onOutreach(applicationId)`; dashboard cards show candidate email, processing/failure/completed states, evidence, threshold recommendation, and explicit outreach confirmation.

- [ ] **Step 1: Write failing backend tests** named `test_dashboard_shows_persisted_groq_result_and_threshold`, `test_retry_is_scoped_to_failed_application`, `test_outreach_requires_recruiter_confirmation_and_records_resend_failure`, and `test_outreach_does_not_send_for_another_recruiters_job`; fake screening queue and email sender.
- [ ] **Step 2: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/reporting/test_screening_and_outreach.py -q`**; expect missing screening/outreach data and route behavior.
- [ ] **Step 3: Implement dashboard mapping, retry route, and persisted Resend outreach**; validate ownership and application/job relationship before any provider call.
- [ ] **Step 4: Add failing dashboard UI tests** named `renders_recommendation_evidence_and_pending_state`, `retries_failed_screening`, and `confirms_outreach_before_sending`; assert score threshold clarity, status, confirmation, and failure display.
- [ ] **Step 5: Implement recruiter dashboard review/retry/outreach UI** with responsive candidate cards, separate assessment invitation control, and explicit confirmation before outreach.
- [ ] **Step 6: Run `cd backend; .venv\Scripts\python.exe -m pytest tests/reporting/test_screening_and_outreach.py tests/reporting/test_dashboard_api.py tests/notifications -q` and `cd frontend; npm test -- --run src/features/reporting/RecruiterDashboard.test.tsx src/features/reporting/RecruiterDashboardPage.test.tsx`; expect all tests to pass.**

### Task 8: Complete routes, startup, documentation, and end-to-end verification

**Files:**
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/features/jobs/JobPages.test.tsx`
- Modify: `frontend/src/App.test.tsx`
- Modify: `backend/src/swifthire/__init__.py`
- Modify: `run.bat`
- Modify: `.env.example`
- Modify: `README.md`
- Modify: `backend/tests/test_health.py`

**Interfaces:**
- `create_app(config_overrides)` initializes the persistent database once and wires all services to the same `Database`.
- `run.bat` starts the Flask API, Vite frontend, and a separate screening worker; it preflights Python 3.11, Node.js 18+, dependencies, and reports missing provider settings without fabricating a successful workflow.
- `.env.example` documents `DATABASE_PATH`, `GROQ_API_KEY`, `GROQ_MODEL`, `RESEND_API_KEY`, `RESEND_FROM_EMAIL`, `FRONTEND_BASE_URL`, and `SECRET_KEY`, with empty provider credentials.
- README documents setup, email verification, job publication/share, applicant disclosure/upload, worker startup, Groq/Resend configuration, and CV/AI limitations.
- Frontend routes preserve current assessment and coding route patterns and add `/auth/verify`, `/recruiter/jobs/new`, and `/jobs/<slug>`.

- [ ] **Step 1: Add end-to-end API test** named `test_verified_recruiter_publishes_job_candidate_is_screened_and_recruiter_sends_outreach`; use a temporary SQLite DB plus fake email/Groq/provider worker, and assert verification before job creation, consent before upload, queued-to-screened dashboard update, and only recruiter-confirmed outreach.
- [ ] **Step 2: Run `cd backend; .venv\Scripts\python.exe -m pytest tests -q`**; expect the complete backend suite to expose any remaining legacy assumptions.
- [ ] **Step 3: Add frontend integration test** named `test_recruiter_auth_publish_share_and_candidate_application_routes`; assert registration pending, verify/login redirect, job create/share URL, public application submission, and queued status.
- [ ] **Step 4: Update `run.bat`, `.env.example`, and README** for the three-process workflow, explicit configuration preflight, local SQLite file, and required provider credentials; do not check in real secrets.
- [ ] **Step 5: Run `cd frontend; npm test -- --run` and `npm run build`; expect all frontend tests and production build to pass.**
- [ ] **Step 6: Run the full backend suite and a local startup smoke check**; confirm `/api/health`, registration failure when Resend is unset, and worker startup/exit behavior without provider credentials. Never send live email or CV data as part of automated validation.

## Plan self-review

- **Spec coverage:** Tasks 1–8 cover durable persistence, verification, login redirect, job create/publish/share, private CV upload and consent, Groq screening queue/worker/retry, recruiter review and manual email, existing decision/assessment/coding behavior, startup, documentation, and end-to-end verification.
- **Step scan:** Each task follows failing test → minimal implementation → focused verification; persistent service contracts are defined before dependent tasks consume them.
- **Type consistency:** The shared `Database`, `get_database`, service constructors, screening result, and frontend callbacks are named consistently across tasks.
- **Review focus:** All five failure modes above have tests in their owning tasks.
- **Proportion:** The plan divides one connected workflow into eight integration milestones; it does not prescribe implementation bodies beyond requirements that must remain stable.
