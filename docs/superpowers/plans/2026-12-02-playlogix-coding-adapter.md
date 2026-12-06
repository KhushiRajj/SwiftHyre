# Playlogix Coding Assessment Adapter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a configurable `PlaylogixClient` adapter (with `mock` and `live` modes, JSON/SOAP result parsing, automatic candidate email delivery, and recruiter UI controls) to SwiftHyre’s coding assessment pipeline.

**Architecture:** Isolate Playlogix API communication and JSON/SOAP parsing in `backend/src/swifthire/coding/playlogix.py`, backed by `BaseConfig` settings. Store per-stage Playlogix assessment state and coding results on `Application`, expose recruiter create/email, pull-sync, and public webhook endpoints, and wire the recruiter controls into `CodingAssessmentConfigPanel.tsx` and `App.tsx`.

**Tech Stack:** Python 3.11+, Flask, stdlib `xml.etree.ElementTree` + `urllib`, SQLite `service_records` persistence, React 18, TypeScript, Tailwind CSS, pytest, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-02-playlogix-coding-adapter-design.md`

## Global Constraints

- Python 3.11+, Flask, SQLite `service_records` persistence via `ApplicationService`, React 18 + TypeScript + Tailwind CSS.
- `PLAYLOGIX_API_KEY` and `PLAYLOGIX_WEBHOOK_SECRET` stay backend-only.
- Candidate must be in `coding_assessment` or `coding_assessment_2` and not `accepted`/`rejected`.
- Parse SOAP XML using `xml.etree.ElementTree` only after rejecting any payload containing `<!DOCTYPE` or `<!ENTITY` declarations (case-insensitive).
- Never fabricate scores in `PLAYLOGIX_MODE=live` on provider error or malformed payload; never report email as sent if the email sender fails.

## Review Focus

- **XML entity / XXE injection in SOAP webhook or fetch:** payload containing `<!DOCTYPE` or `<!ENTITY` must raise `PlaylogixError` / return HTTP `400` before XML parsing — tested in Task 1 and Task 3.
- **Stale webhook for an earlier coding stage:** webhook arriving for `coding_assessment` after candidate advanced to `ai_interview` or `rejected` must return HTTP `409` without overwriting `external_coding_result` or `application.status` — tested in Task 3.
- **Email delivery failure after `create_assessment` succeeds:** must save `playlogix_assessment` with `status='email_failed'` and return HTTP `200` with `status='failed'`, and retrying must reuse the existing `assessment_link` without calling `create_assessment` again — tested in Task 2.
- **Invalid or out-of-range score in JSON/SOAP result:** missing score, non-numeric score, or score outside `0..100` must raise `PlaylogixError` rather than storing a bad score — tested in Task 1.
- **Missing live credentials or webhook secret in `live` mode:** `PLAYLOGIX_MODE=live` without `PLAYLOGIX_BASE_URL`/`PLAYLOGIX_API_KEY` or webhook without `PLAYLOGIX_WEBHOOK_SECRET` must fail closed (`PlaylogixError` / HTTP `401` or `502`) — tested in Task 1 and Task 3.

---

### Task 1: Playlogix Config & `PlaylogixClient` Adapter (Mock, Live, JSON/SOAP Parser)

**Files:**
- Modify: `backend/src/swifthire/config.py:5-21`
- Modify: `.env.example`
- Create: `backend/src/swifthire/coding/playlogix.py`
- Test: `backend/tests/coding/test_playlogix.py`

**Interfaces:**
- Produces:
  - `BaseConfig.PLAYLOGIX_MODE` (`'mock'` default), `PLAYLOGIX_BASE_URL`, `PLAYLOGIX_API_KEY`, `PLAYLOGIX_FORMAT` (`'json'` default), `PLAYLOGIX_WEBHOOK_SECRET`
  - `PlaylogixError(Exception)`
  - `PlaylogixClient(mode: str, base_url: str = '', api_key: str = '', response_format: str = 'json', http_opener=None)`
  - `PlaylogixClient.from_config(config: Mapping[str, Any]) -> PlaylogixClient`
  - `PlaylogixClient.create_assessment(candidate_id: str, candidate_name: str, difficulty_level: str, dsa_count: int = 2, aptitude: bool = True) -> dict` returning `{'provider_assessment_id': str, 'assessment_link': str, 'raw_format': str}`
  - `PlaylogixClient.fetch_results(provider_assessment_id: str, mock_score: int | None = None) -> dict` returning `{'score': int, 'summary': str, 'details': dict, 'raw_format': str}`
  - `PlaylogixClient.parse_result_payload(raw_body: str | bytes, content_type: str = '') -> dict` returning `{'score': int, 'summary': str, 'details': dict, 'raw_format': str, 'provider_assessment_id': str | None, 'candidate_id': str | None}`

- [ ] **Step 1: Write failing unit tests for `PlaylogixClient` in `backend/tests/coding/test_playlogix.py`**

```python
import pytest
from swifthire.coding.playlogix import PlaylogixClient, PlaylogixError


def test_mock_create_and_fetch_assessment():
    client = PlaylogixClient(mode='mock')
    created = client.create_assessment(
        candidate_id='app-1',
        candidate_name='Ada Lovelace',
        difficulty_level='medium',
        dsa_count=2,
        aptitude=True,
    )
    assert created['provider_assessment_id'].startswith('plx-')
    assert created['assessment_link'].startswith('https://playlogix.mock/assessment/')
    result = client.fetch_results(created['provider_assessment_id'], mock_score=84)
    assert result['score'] == 84
    assert result['raw_format'] == 'json'


def test_parse_json_and_soap_results_and_reject_unsafe_xml():
    client = PlaylogixClient(mode='mock')
    json_res = client.parse_result_payload(
        '{"assessment_id":"plx-1","candidate_id":"app-1","score":88,"dsa_score":90,"aptitude_score":85,"summary":"Strong DSA"}',
        content_type='application/json',
    )
    assert json_res['score'] == 88
    assert json_res['provider_assessment_id'] == 'plx-1'

    soap_xml = '''<?xml version="1.0" encoding="utf-8"?>
    <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
      <soap:Body>
        <AssessmentResult>
          <AssessmentId>plx-2</AssessmentId>
          <CandidateId>app-2</CandidateId>
          <Score>76</Score>
          <Summary>Passed 2 DSA problems</Summary>
        </AssessmentResult>
      </soap:Body>
    </soap:Envelope>'''
    soap_res = client.parse_result_payload(soap_xml, content_type='text/xml')
    assert soap_res['score'] == 76
    assert soap_res['raw_format'] == 'soap'
    assert soap_res['candidate_id'] == 'app-2'

    with pytest.raises(PlaylogixError):
        client.parse_result_payload('<!DOCTYPE foo [<!ENTITY xxe "bad">]><Score>50</Score>', content_type='application/xml')


def test_parse_rejects_invalid_score_and_live_requires_config():
    client = PlaylogixClient(mode='mock')
    with pytest.raises(PlaylogixError):
        client.parse_result_payload('{"score": 140}', content_type='application/json')

    live_client = PlaylogixClient(mode='live', base_url='', api_key='')
    with pytest.raises(PlaylogixError):
        live_client.create_assessment('app-1', 'Ada', 'medium', 2, True)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/coding/test_playlogix.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'swifthire.coding.playlogix'`.

- [ ] **Step 3: Add `PLAYLOGIX_*` settings to `backend/src/swifthire/config.py` and `.env.example`**

Add `PLAYLOGIX_MODE` (default `'mock'`), `PLAYLOGIX_BASE_URL`, `PLAYLOGIX_API_KEY`, `PLAYLOGIX_FORMAT` (default `'json'`), and `PLAYLOGIX_WEBHOOK_SECRET` to `BaseConfig` and document them in `.env.example`.

- [ ] **Step 4: Implement `PlaylogixClient` and `PlaylogixError` in `backend/src/swifthire/coding/playlogix.py`**

Implement `create_assessment`, `fetch_results`, and `parse_result_payload` (JSON + namespace-agnostic SOAP XML parsing via `xml.etree.ElementTree`, rejecting `<!DOCTYPE` / `<!ENTITY` case-insensitively and validating integer scores `0..100`).

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/coding/test_playlogix.py -q`
Expected: 3 passed.

- [ ] **Step 6: Commit**

```bash
git add .env.example backend/src/swifthire/config.py backend/src/swifthire/coding/playlogix.py backend/tests/coding/test_playlogix.py
git commit -m "feat: add PlaylogixConfig and PlaylogixClient adapter with JSON/SOAP support"
```

---

### Task 2: Application Persistence, Multi-Round Workflow Gating, and Recruiter Playlogix Routes

**Files:**
- Modify: `backend/src/swifthire/applications/models.py:22-41`
- Modify: `backend/src/swifthire/applications/recruiter_routes.py:139-145,239-290`
- Modify: `backend/src/swifthire/workflow/service.py:88-104`
- Modify: `backend/src/swifthire/jobs/routes.py:60-62,125-135`
- Test: `backend/tests/coding/test_playlogix_routes.py`

**Interfaces:**
- Consumes: `PlaylogixClient`, `PlaylogixError` from Task 1.
- Produces:
  - `Application.playlogix_assessment: dict | None`, `Application.playlogix_assessments: dict | None`, `Application.external_coding_results: dict | None`
  - `POST /api/recruiter/jobs/<job_id>/applications/<application_id>/playlogix/assessment`
  - `POST /api/recruiter/jobs/<job_id>/applications/<application_id>/playlogix/sync`
  - `GET /api/recruiter/jobs/<job_id>/applications/<application_id>` includes `playlogix_assessment` and `playlogix_assessments`

- [ ] **Step 1: Write failing integration tests in `backend/tests/coding/test_playlogix_routes.py`**

Test:
1. Creating a job with `['online_assessment', 'coding_assessment', 'ai_interview']` and empty `coding_assessment_url` succeeds when `PLAYLOGIX_MODE` is configured (`mock` or `live`).
2. `POST .../playlogix/assessment` creates a Playlogix link, emails it to the candidate via the test email outbox, sets `shortlist_email_status == 'sent'`, `application.status == 'shortlisted'`, and returns `200`.
3. When email sending fails, `POST .../playlogix/assessment` saves `status='email_failed'` and returns `200` with `status='failed'`; a second `POST .../playlogix/assessment` retries emailing the *same* `assessment_link` without calling `create_assessment` again.
4. When `status` is `'invited'`, a second `POST .../playlogix/assessment` returns `409`.
5. `POST .../playlogix/sync` with `mock_score=82` updates `external_coding_result`, `external_coding_results[stage]`, and sets `application.status = 'coding_completed'`; advancing `coding_assessment_2` in `WorkflowService` checks `external_coding_results['coding_assessment_2']` (or `external_coding_result`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/coding/test_playlogix_routes.py -q`
Expected: FAIL with 404 on Playlogix endpoints.

- [ ] **Step 3: Update `Application` model, `jobs/routes.py`, and `workflow/service.py`**

- Add `playlogix_assessment`, `playlogix_assessments`, and `external_coding_results` to `Application` (`models.py`).
- In `jobs/routes.py`, relax the `coding_assessment_url` requirement when `current_app.config.get('PLAYLOGIX_MODE')` is set.
- In `workflow/service.py`, gate `coding_assessment_2` on its stage coding result (`external_coding_results.get('coding_assessment_2')` or `external_coding_result`) and `job.recommendation_threshold`.

- [ ] **Step 4: Add recruiter Playlogix routes in `backend/src/swifthire/applications/recruiter_routes.py`**

- Expose `playlogix_assessment` (for `application.current_stage`) and `playlogix_assessments` in `get_application`.
- Implement `POST /jobs/<job_id>/applications/<application_id>/playlogix/assessment` with `email_failed` retry reuse, `409` guard on `invited`/`completed`, `PlaylogixClient.from_config(current_app.config).create_assessment(...)`, and `email_sender.send(...)`.
- Implement `POST /jobs/<job_id>/applications/<application_id>/playlogix/sync` fetching results, storing `external_coding_result` + `external_coding_results[stage]`, and updating `application.status` (`coding_completed` / `coding_not_passed`).

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/coding/test_playlogix_routes.py tests/workflow/test_decisions.py tests/jobs/test_job_routes.py -q`
Expected: All passed.

- [ ] **Step 6: Commit**

```bash
git add backend/src/swifthire/applications/models.py backend/src/swifthire/applications/recruiter_routes.py backend/src/swifthire/workflow/service.py backend/src/swifthire/jobs/routes.py backend/tests/coding/test_playlogix_routes.py
git commit -m "feat: add recruiter Playlogix assessment creation, email retry, and sync routes"
```

---

### Task 3: Public Playlogix Results Webhook (JSON & SOAP + Stale-Stage Guard)

**Files:**
- Modify: `backend/src/swifthire/coding/routes.py:160-175`
- Modify: `backend/tests/coding/test_playlogix_routes.py`

**Interfaces:**
- Consumes: `PlaylogixClient.parse_result_payload`, `PlaylogixError` from Task 1; `Application` fields from Task 2.
- Produces: `POST /api/public/coding/playlogix/webhook`

- [ ] **Step 1: Add failing webhook tests to `backend/tests/coding/test_playlogix_routes.py`**

Test:
1. Valid JSON webhook updates the matching application's `external_coding_result`, `external_coding_results[stage]`, `playlogix_assessment['status'] = 'completed'`, and `application.status`.
2. Valid SOAP XML webhook updates the matching application's result and status.
3. Unsafe XML (`<!DOCTYPE` / `<!ENTITY`) returns `400`.
4. Invalid/missing `X-Playlogix-Secret` when `PLAYLOGIX_WEBHOOK_SECRET` is configured (or missing secret in `PLAYLOGIX_MODE=live`) returns `401`.
5. Webhook for a past coding stage (after candidate moved to `ai_interview` or `rejected`) returns `409` without mutating `external_coding_result` or `application.status`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/coding/test_playlogix_routes.py -k webhook -q`
Expected: FAIL with 404.

- [ ] **Step 3: Implement `POST /api/public/coding/playlogix/webhook` in `backend/src/swifthire/coding/routes.py`**

Verify webhook secret (`X-Playlogix-Secret` or `Authorization: Bearer ...`), parse body via `PlaylogixClient.from_config(current_app.config).parse_result_payload(request.get_data(), request.content_type or '')`, match application by `provider_assessment_id` first (then `candidate_id` on active coding stage), enforce stale-stage `409` guard, persist result, and return `200`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend; .venv\Scripts\python.exe -m pytest tests/coding/test_playlogix_routes.py -q`
Expected: All passed.

- [ ] **Step 5: Commit**

```bash
git add backend/src/swifthire/coding/routes.py backend/tests/coding/test_playlogix_routes.py
git commit -m "feat: add Playlogix JSON/SOAP webhook endpoint with stale-stage guard"
```

---

### Task 4: Frontend Playlogix Controls in `CodingAssessmentConfigPanel` & `App.tsx`

**Files:**
- Modify: `frontend/src/features/coding/CodingAssessmentConfigPanel.tsx:1-53`
- Modify: `frontend/src/App.tsx:220-260,365-380`
- Test: `frontend/src/features/coding/CodingPages.test.tsx`

**Interfaces:**
- Consumes: `POST /api/recruiter/jobs/<jobId>/applications/<applicationId>/playlogix/assessment`, `POST .../playlogix/sync`, and `playlogix_assessment` from `GET .../applications/<applicationId>`.
- Produces: Recruiter UI for Difficulty Level, DSA count (default `2`), Aptitude toggle, **Generate & Email Playlogix Link** (and **Retry Email** when `email_failed`), link/status display, and **Sync Playlogix Results** button.

- [ ] **Step 1: Write failing Vitest tests in `frontend/src/features/coding/CodingPages.test.tsx`**

Test:
1. Rendering `CodingAssessmentConfigPanel` with `playlogixAssessment={null}` shows Difficulty Level, DSA count (default `2`), Aptitude checkbox (checked by default), and **Generate & Email Playlogix Link** button; submitting calls `POST .../playlogix/assessment` with `{ difficulty_level, dsa_count: 2, aptitude: true }` and displays the returned `assessment_link`.
2. Rendering with `playlogixAssessment={{ status: 'invited', assessment_link: 'https://playlogix.mock/assessment/plx-1', ... }}` shows **Sync Playlogix Results** and calls `POST .../playlogix/sync` on click, invoking `onUpdated`.
3. Rendering with `playlogixAssessment={{ status: 'email_failed', ... }}` shows **Retry Email**.

- [ ] **Step 2: Run Vitest to verify it fails**

Run: `cd frontend; npm test -- --run src/features/coding/CodingPages.test.tsx`
Expected: FAIL because Playlogix controls are not yet rendered.

- [ ] **Step 3: Update `CodingAssessmentConfigPanel.tsx` and `App.tsx`**

- Add `playlogixAssessment` prop and `onUpdated?: () => void` callback to `CodingAssessmentConfigPanel`.
- Add the Playlogix form/action section (Difficulty Level, DSA count default `2`, Aptitude toggle, Generate & Email / Retry Email, Assessment Link display, and Sync Playlogix Results button) while preserving the existing brief form.
- Pass `application.playlogix_assessment` and reload callback from `App.tsx`.

- [ ] **Step 4: Run full frontend & backend test suites**

Run: `cd frontend; npm test -- --run`
Run: `cd backend; .venv\Scripts\python.exe -m pytest -q`
Expected: All frontend and backend tests pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/features/coding/CodingAssessmentConfigPanel.tsx frontend/src/App.tsx frontend/src/features/coding/CodingPages.test.tsx
git commit -m "feat: add Playlogix assessment generation and sync controls to recruiter UI"
```

---

## Self-Review

1. **Spec coverage:** Config (`PLAYLOGIX_*`), `PlaylogixClient` (`mock`/`live`, JSON/SOAP, XXE guard), `Application` per-stage persistence, `workflow/service.py` `coding_assessment_2` gating, `jobs/routes.py` `coding_assessment_url` relaxation, recruiter create/retry/sync routes, public webhook with stale-stage guard, and frontend controls in `CodingAssessmentConfigPanel.tsx` + `App.tsx` are all mapped to Tasks 1–4.
2. **Type/name consistency:** `PlaylogixClient`, `PlaylogixError`, `create_assessment`, `fetch_results`, `parse_result_payload`, `playlogix_assessment`, `playlogix_assessments`, `external_coding_results` match across all tasks.
3. **Review Focus coverage:** All 5 edge cases (XXE/entity rejection, stale webhook `409`, email failure + link reuse, invalid score `0..100`, missing live credentials/secret) have explicit tests in Tasks 1–3.
