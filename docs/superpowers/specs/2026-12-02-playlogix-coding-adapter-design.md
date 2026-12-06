# Playlogix Coding Assessment Adapter Design

## Intent & Why

SwiftHyre’s main coding round currently relies on a static job-level external URL and manual recruiter score entry (`external_coding_result`). To support **Playlogix** as an automated coding assessment provider—and to test the full recruiter-to-candidate workflow before Playlogix’s live API documentation is finalized—SwiftHyre needs a configurable `PlaylogixClient` adapter with a built-in `mock` mode.

Once Playlogix’s endpoint URLs and schemas are provided, only the HTTP/SOAP transport mapping in the adapter needs to be filled in; the recruiter UI, email delivery, persistence, and result ingestion will already be wired end-to-end.

## Goals, Non-Goals, and Anti-Goals

### Goals
- Support Playlogix’s documented inputs: `candidate_id` (SwiftHyre `application.id`), `candidate_name` (`application.applicant_name`), `difficulty_level` (`easy | medium | hard`), `dsa_count` (integer, default `2`), and `aptitude` (boolean, default `true`).
- Generate a per-candidate `assessment_link` and `provider_assessment_id`, store them on the application, and email the link to the candidate via SwiftHyre’s configured email sender (local `/dev/email-outbox` or Brevo).
- Ingest Playlogix **Results** in either **JSON** or **SOAP (XML)** format via both a recruiter-triggered **Sync Results** pull action and a provider **webhook** endpoint.
- Normalize parsed results into SwiftHyre’s existing `external_coding_result` shape (`score`, `summary`, `recorded_at`, plus optional `provider`, `raw_format`, `details`) so downstream threshold evaluation and human-controlled stage advancement work unchanged.
- Provide a `mock` mode (`PLAYLOGIX_MODE=mock`) so the entire flow can be exercised and tested locally without live Playlogix credentials.

### Non-Goals
- Hardcoding unverified production Playlogix URLs, SOAP namespaces, or auth headers before API docs are provided.
- Automatically advancing or rejecting candidates out of the coding stage without recruiter review (a score only updates `application.status` to `coding_completed` or `coding_not_passed`, matching existing behavior).
- Removing the legacy in-platform OnlineCompiler.io challenge flow or manual external score entry.

### Anti-Goals
- Returning fabricated scores when `PLAYLOGIX_MODE=live` and the provider errors or returns malformed JSON/SOAP.
- Reporting an assessment email as sent if the email sender fails.
- Allowing arbitrary XML entity expansion (XXE/billion laughs) when parsing SOAP payloads.

## Constraints

- **Stack:** Python 3.11+, Flask, SQLite `service_records` persistence via `ApplicationService`, React 18 + TypeScript + Tailwind CSS.
- **Secrets:** `PLAYLOGIX_API_KEY` and `PLAYLOGIX_WEBHOOK_SECRET` stay backend-only.
- **Stage gating:** Candidate must be in a coding stage (`coding_assessment` or `coding_assessment_2`) and not `accepted`/`rejected`.
- **XML safety:** Parse SOAP XML using Python’s `xml.etree.ElementTree` only after rejecting any payload containing `<!DOCTYPE` or `<!ENTITY` declarations (case-insensitive).

## Approaches Considered

1. **Approach 1 (Selected): Configurable `PlaylogixClient` Adapter + Mock Mode**
   - Isolate Playlogix creation, result fetching, and JSON/SOAP parsing in `backend/src/swifthire/coding/playlogix.py` behind `PLAYLOGIX_MODE=mock|live`.
   - Support both pull-sync and webhook ingestion, and email the generated link automatically on creation.
   - *Why chosen:* Works end-to-end today in `mock` mode, handles both JSON and SOAP, and requires minimal changes when live API docs arrive.
2. **Approach 2: Push-Only Webhook Integration**
   - Generate links and only accept results via webhook, with no pull/sync client.
   - *Trade-off:* Fails if Playlogix only provides a polling/GET results endpoint or if local dev cannot receive external webhooks.
3. **Approach 3: Manual Entry + JSON/SOAP Paste Import**
   - Keep static job links and add a recruiter textarea to paste Playlogix JSON/SOAP output.
   - *Trade-off:* Does not automate per-candidate link generation or candidate emailing.

## Architecture & Data Flow

### 1. Configuration (`backend/src/swifthire/config.py`)
Add environment-backed settings to `BaseConfig`:
- `PLAYLOGIX_MODE`: `'mock'` (default) or `'live'`.
- `PLAYLOGIX_BASE_URL`: Base URL for live Playlogix API (required when `PLAYLOGIX_MODE=live`).
- `PLAYLOGIX_API_KEY`: Server-side API key/token for live Playlogix requests.
- `PLAYLOGIX_FORMAT`: `'json'` (default) or `'soap'`.
- `PLAYLOGIX_WEBHOOK_SECRET`: Shared secret for authenticating incoming Playlogix result webhooks (`X-Playlogix-Secret` or `Authorization: Bearer ...`).

### 2. Provider Adapter (`backend/src/swifthire/coding/playlogix.py`)
Define `PlaylogixError(Exception)` and `PlaylogixClient`:
- `create_assessment(candidate_id: str, candidate_name: str, difficulty_level: str, dsa_count: int, aptitude: bool) -> dict`
  - Returns `{'provider_assessment_id': str, 'assessment_link': str, 'raw_format': 'json' | 'soap'}`.
  - In `mock` mode: returns a deterministic/UUID-backed `provider_assessment_id` and a local/mock assessment URL (e.g. `https://playlogix.mock/assessment/<id>`), with no external network call.
  - In `live` mode: requires `PLAYLOGIX_BASE_URL` and `PLAYLOGIX_API_KEY`; posts the input payload and parses `assessment_link` / `provider_assessment_id`, raising `PlaylogixError` on missing config, HTTP errors, timeouts, or invalid responses.
- `fetch_results(provider_assessment_id: str) -> dict`
  - Returns normalized result `{'score': int, 'summary': str, 'details': dict, 'raw_format': str}`.
  - In `mock` mode: returns a deterministic or simulated passing/completed mock result (or reads a mock result stored on the assessment) so recruiters can test `Sync Results`.
  - In `live` mode: calls Playlogix’s results endpoint and delegates to `parse_result_payload(...)`.
- `parse_result_payload(raw_body: str | bytes, content_type: str = '') -> dict`
  - Supports **JSON** (`score`, `total_score`, `percentage`, `summary`/`feedback`, `dsa_score`, `aptitude_score`, `candidate_id`/`assessment_id`) and **SOAP XML** (rejects `<!DOCTYPE` / `<!ENTITY`, parses `<Body>` elements case-insensitively/namespace-agnostically for `Score`/`TotalScore`/`Percentage`, `Summary`/`Status`, `CandidateId`/`AssessmentId`).
  - Validates `score` as an integer `0..100` (rounding float percentages if needed) and raises `PlaylogixError` on malformed payloads.

### 3. Persistence (`backend/src/swifthire/applications/models.py`)
Add optional fields on `Application`:
- `playlogix_assessment: dict | None = None` (current coding round) and `playlogix_assessments: dict | None = None` (keyed by stage: `coding_assessment`, `coding_assessment_2`), storing:
  - `provider_assessment_id`, `assessment_link`, `difficulty_level`, `dsa_count`, `aptitude`, `status` (`'invited' | 'email_failed' | 'completed'`), `email_status`, `created_at`, `synced_at`.
- *(Design Call)* Store per-stage results in `external_coding_results: dict | None = None` keyed by stage, while keeping `external_coding_result` pointing to the active coding stage’s result for backwards compatibility. Update `workflow/service.py` so `coding_assessment_2` is gated on its coding result the same way as `coding_assessment`.

### 4. Backend Routes
- **`POST /api/recruiter/jobs/<job_id>/applications/<application_id>/playlogix/assessment`** (recruiter auth + job ownership):
  - *(Design Call — Preconditions)* Requires `application.current_stage in {'coding_assessment', 'coding_assessment_2'}` and `application.status not in {'accepted', 'rejected'}` (does not re-check `screening_result.eligible`, since advancing to the coding stage already gated that). Also relax `job.coding_assessment_url` requirement in `jobs/routes.py` when Playlogix is enabled/used so recruiters don’t need a dummy static URL.
  - *(Design Call — Idempotency & Retry)* If the current stage already has `playlogix_assessment` with `status == 'email_failed'`, retry emailing the existing `assessment_link` without calling `PlaylogixClient.create_assessment` again. If `status` is `'invited'` or `'completed'`, return HTTP `409` to prevent accidental duplicate provider assessments.
  - Validates `difficulty_level` (`easy | medium | hard`), `dsa_count` (int `1..10`, default `2`), `aptitude` (bool, default `True`).
  - Calls `PlaylogixClient.create_assessment(candidate_id=application.id, candidate_name=application.applicant_name, ...)`.
  - Emails `assessment_link` to `application.email` via `current_app.extensions['email_sender'].send(...)`.
  - *(Design Call — Email Failure Contract)* Saves `playlogix_assessment` and returns HTTP `200` with `{'status': result.status, 'error': result.error, 'playlogix_assessment': ...}` (matching `/shortlist`), setting `status: 'email_failed'` if email fails so the link is preserved and retryable. When email succeeds, sets `shortlist_email_status = 'sent'` and `application.status = 'shortlisted'`.
- **`POST /api/recruiter/jobs/<job_id>/applications/<application_id>/playlogix/sync`** (recruiter auth + job ownership):
  - Requires an existing `playlogix_assessment` for the current stage with `provider_assessment_id`.
  - Calls `PlaylogixClient.fetch_results(provider_assessment_id)` (in `mock` mode, accepts optional `mock_score` override in request body for testing pass/fail thresholds).
  - Writes `application.external_coding_result` (and `external_coding_results[stage]`) and updates `application.status` (`'coding_completed'` if `score >= job.recommendation_threshold` else `'coding_not_passed'`).
- **`POST /api/public/coding/playlogix/webhook`**:
  - Verifies `PLAYLOGIX_WEBHOOK_SECRET` (if configured; rejects if missing in `live` mode).
  - Parses raw JSON or SOAP XML body via `PlaylogixClient.parse_result_payload(...)`.
  - *(Design Call — Stale Webhook Guard)* Matches by `provider_assessment_id` first (falling back to `candidate_id` only for the active coding stage). If the matched stage is no longer `application.current_stage` or `application.status in {'accepted', 'rejected'}`, ignores/rejects (`409`) without overwriting `external_coding_result` or resetting `application.status`.
- Expose `playlogix_assessment` and `playlogix_assessments` in `GET /api/recruiter/jobs/<job_id>/applications/<application_id>`.

### 5. Frontend (`frontend/src/features/coding/` & `ApplicationReviewPage.tsx`)
- Extend [CodingAssessmentConfigPanel.tsx](file:///c:/Users/khush/OneDrive/Desktop/SwiftHyre/frontend/src/features/coding/CodingAssessmentConfigPanel.tsx) (or add a dedicated Playlogix section inside it) with:
  - **Difficulty Level** (`easy`, `medium`, `hard`)
  - **DSA Questions** (number input, default `2`)
  - **Include Aptitude** (checkbox/toggle, default checked)
  - **Generate & Email Playlogix Link** button
  - Status display showing the generated `assessment_link`, email delivery status, and a **Sync Playlogix Results** button once invited.
- Keep the existing brief fields (`level`, `topics`, `resume_points`, `technologies`) and manual score entry functional.

## Left to the Builder

- Exact Tailwind/CSS class composition matching the existing dark theme in `frontend/src/styles/base.css` and `coding.css`.
- Unit and integration tests in `backend/tests/coding/` and `frontend/src/features/coding/CodingPages.test.tsx` covering `mock` mode, `live` mode error handling, JSON + SOAP parsing (including XML entity rejection), email failure handling, and webhook ingestion.
