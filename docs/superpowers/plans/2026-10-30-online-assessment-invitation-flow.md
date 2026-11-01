# Online Assessment Invitation Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the recruiter-to-candidate online assessment journey with real Resend email delivery, token-based quiz completion, and recruiter-visible invitation and score states.

**Architecture:** Keep the existing Flask assessment service and React app. Configure a Resend sender in the Flask app, send a candidate URL for the existing shuffled quiz, validate and consume answers once, project invitation state through the existing dashboard API, and add invite/quiz interactions to the dashboard and candidate routes.

**Tech Stack:** Python 3.11+, Flask, Python standard-library `urllib`, React 18, TypeScript, Vitest, pytest.

**Spec:** `docs/superpowers/specs/2026-10-30-online-assessment-invitation-flow-design.md`

## Global Constraints

- This flow supports only `online_assessment`.
- Keep `RESEND_API_KEY` server-side and add `RESEND_FROM_EMAIL` for a verified sender. Configure `FRONTEND_BASE_URL` to construct the candidate URL; provide a localhost development default, and document production configuration.
- A successful response means Resend accepted the request, not that the recipient's inbox received it.
- Assessment tokens have no time-based expiry; they remain valid until submitted, revoked by a retry, or invalidated by a backend restart.
- The candidate read response excludes answer keys. A consumed token can return only a completed status on GET; it must not return questions, answers, or score.
- Use the existing Python runtime and standard library rather than adding a dependency.
- Real email delivery during automated tests; tests will use a controlled sender/HTTP transport.
- Assessment and workflow services are in-memory. This work preserves that existing limitation.

## Review Focus

- Missing email credentials must produce an explicit failed invitation rather than a false success — test in Task 1.
- Resend rejection, timeout, and transport failure must be retryable and must not leak the API key — test in Task 1.
- Incomplete, malformed, extra, or invalid-choice answers must not consume a token or produce a score — test in Task 2.
- Submitted and revoked tokens must not reveal questions, answers, or scores and must not accept another submission — test in Task 2.
- Duplicate invitations for a still-active quiz and invitations for the wrong stage must be rejected without sending email — test in Task 2.

---

### Task 1: Configure real Resend email delivery

**Files:**
- Modify: `backend/src/swifthire/notifications/resend.py`
- Modify: `backend/src/swifthire/config.py`
- Modify: `backend/src/swifthire/__init__.py`
- Modify: `README.md`
- Create: `backend/tests/notifications/test_resend.py`

**Interfaces:**
- Produce `ResendEmailSender(api_key: str | None, from_email: str | None, timeout_seconds: float = 10.0)`.
- `ResendEmailSender.send(to: str, subject: str, text: str, idempotency_key: str) -> SendResult` posts JSON to `https://api.resend.com/emails` with Bearer authentication, the configured sender, and the idempotency key.
- Configure Flask settings `RESEND_API_KEY`, `RESEND_FROM_EMAIL`, and `FRONTEND_BASE_URL`; default the frontend base URL to `http://localhost:5173`.
- Register the sender as `app.extensions['email_sender']` so routes use the configured instance and tests can replace it.

- [ ] **Step 1: Write sender tests** named `test_send_posts_resend_payload_and_returns_message_id`, `test_missing_configuration_returns_failed`, `test_provider_error_returns_failed_without_leaking_credentials`, `test_transport_error_returns_failed`, and `test_transport_timeout_returns_failed`. Mock `urlopen`; assert request URL, JSON payload, Authorization and Idempotency-Key headers, finite timeout, returned Resend message ID, and failed result on error.
- [ ] **Step 2: Run the tests and verify failure** with `python -m pytest tests/notifications/test_resend.py -q` from `backend`.
- [ ] **Step 3: Implement the configured Resend sender and Flask extension.** Use `urllib.request`, catch only expected HTTP/URL/timeout errors, and return a failed `SendResult` when configuration is absent or the provider does not accept the request.
- [ ] **Step 4: Document deployment settings in `README.md`.** State that the sender address must be verified, the key is server-only, API acceptance is not inbox delivery, and local/test setup must not send real mail.
- [ ] **Step 5: Run sender tests** with `python -m pytest tests/notifications/test_resend.py -q` from `backend`; expect all five tests to pass.
- [ ] **Step 6: Commit** as `feat: add Resend email delivery`.

### Task 2: Harden online quiz invitation and token lifecycle

**Files:**
- Modify: `backend/src/swifthire/assessments/models.py`
- Modify: `backend/src/swifthire/assessments/service.py`
- Modify: `backend/src/swifthire/assessments/routes.py`
- Modify: `backend/tests/assessments/test_online_assessment.py`

**Interfaces:**
- Keep `AssessmentService.create_assessment(application_id: str, job_id: str, stage: str) -> Assessment`; before issuing a replacement invitation, revoke prior failed invitations for the same application and stage.
- Add `AssessmentService.revoke_failed_invitations(application_id: str, stage: str) -> None`.
- Keep `AssessmentService.submit_answers(token: str, answers: dict[str, str]) -> Assessment`; reject incomplete, extra, unknown-question, invalid-choice, revoked, or already-consumed submissions without mutating the assessment.
- Build the emailed link as `<FRONTEND_BASE_URL>/assessments/<URL-encoded token>`. A failed Resend request leaves its assessment unavailable; a retry revokes that token and issues a new one.
- An invitation is allowed only for `online_assessment`, for a recruiter-owned job and its application, while that application is at the online-assessment stage and has no active delivered invitation or submitted quiz. Return HTTP 409 for duplicates or wrong-stage requests.
- Return HTTP 400 for a malformed, incomplete, extra, unknown-question, or invalid-choice answer map.
- `GET /api/assessments/<token>` returns questions without answers while pending; for a submitted token it returns only `{"status":"submitted"}`; invalid/revoked tokens are unavailable. Submission returns status and score to the submitting client only.

- [ ] **Step 1: Add failing backend tests** for online-only invite validation, duplicate-active invite rejection, Resend acceptance and failure with a candidate URL, retry invalidating the prior token, complete valid scoring, incomplete/invalid answer rejection without state mutation, answer-key exclusion, and submitted-token reload returning status only.
- [ ] **Step 2: Run `python -m pytest tests/assessments/test_online_assessment.py -q`** from `backend` and confirm the new cases fail against current behavior.
- [ ] **Step 3: Implement the service and route behavior.** Use the configured `email_sender` extension; use subject `Your online assessment for <job title>` and include the job title and candidate URL in the email body; keep status `sent` only when Resend accepts; reject unsupported stages and active duplicate invitations; revoke failed invitations before retry; validate the full answer map before marking the token used or calculating a score.
- [ ] **Step 4: Run assessment tests** with `python -m pytest tests/assessments/test_online_assessment.py -q` from `backend`; expect all cases to pass.
- [ ] **Step 5: Commit** as `fix: enforce online assessment invitation lifecycle`.

### Task 3: Report invitation lifecycle in recruiter dashboard data

**Files:**
- Modify: `backend/src/swifthire/reporting/service.py`
- Modify: `backend/tests/reporting/test_dashboard_api.py`

**Interfaces:**
- Add `assessment_invitation: {state: 'not_invited' | 'accepted' | 'failed' | 'submitted'}` to each candidate in the job dashboard response.
- Derive the state from the latest online assessment: none maps to `not_invited`, `pending_review` maps to `accepted`, `not_sent` or revoked maps to `failed`, and a scored submission maps to `submitted`.
- Preserve the existing `stage_results` result-state and score format; never include tokens, answers, or answer keys in dashboard data.

- [ ] **Step 1: Add failing dashboard tests** for all four invitation states, latest-attempt selection after retry, submitted score projection, and absence of tokens/answer material.
- [ ] **Step 2: Run `python -m pytest tests/reporting/test_dashboard_api.py -q`** from `backend` and verify the new assertions fail.
- [ ] **Step 3: Implement the dashboard invitation projection** using `AssessmentService.get_application_assessments`; select the latest assessment for the online stage and emit only the defined state and existing safe score fields.
- [ ] **Step 4: Run reporting tests** with `python -m pytest tests/reporting/test_dashboard_api.py -q` from `backend`; expect all cases to pass.
- [ ] **Step 5: Commit** as `feat: report assessment invitation state`.

### Task 4: Add recruiter invite controls to candidate dashboard cards

**Files:**
- Modify: `frontend/src/features/reporting/RecruiterDashboard.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboardPage.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboard.test.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboardPage.test.tsx`

**Interfaces:**
- Extend dashboard candidate data with `assessment_invitation.state` from Task 3.
- Add optional prop `onInvite(applicationId: string, stage: 'online_assessment'): Promise<void>` to `RecruiterDashboard`.
- `RecruiterDashboardPage` posts `{"stage":"online_assessment"}` to `/api/recruiter/jobs/<jobId>/applications/<applicationId>/invite`, then reloads the dashboard after success.
- Display accepted status as “Email accepted by Resend” (not “delivered”); show explicit failed status with retry action. Only show invite controls for a current online-assessment application with `not_invited` or `failed` invitation state.

- [ ] **Step 1: Add failing dashboard component tests** for invite eligibility, confirmation/cancel, pending disablement, accepted status wording, failed state/retry, and visible request errors.
- [ ] **Step 2: Add failing page tests** asserting the invite POST method, URL, credentials, JSON stage, and dashboard refresh after success; assert errors remain visible on failure.
- [ ] **Step 3: Run focused frontend tests** with `npm test -- --run src/features/reporting/RecruiterDashboard.test.tsx src/features/reporting/RecruiterDashboardPage.test.tsx` from `frontend`; verify new cases fail.
- [ ] **Step 4: Implement dashboard invitation props and lifecycle.** Preserve existing decision behavior; confirm before sending, disable while pending, refresh after success, and permit retry only after a failed request.
- [ ] **Step 5: Run the focused frontend tests** with the same command; expect all cases to pass.
- [ ] **Step 6: Commit** as `feat: add recruiter assessment invitations`.

### Task 5: Complete candidate quiz route and submission UI

**Files:**
- Modify: `frontend/src/features/assessments/CandidateAssessmentPage.tsx`
- Modify: `frontend/src/features/assessments/AssessmentPages.test.tsx`
- Create: `frontend/src/features/assessments/AssessmentRoutePage.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/App.test.tsx`

**Interfaces:**
- `AssessmentRoutePage({ token }: { token: string })` loads `GET /api/assessments/<encoded-token>` and submits `POST /api/assessments/<encoded-token>/submit` with `{"answers": Record<string,string>}` through `requestJson`.
- Candidate assessment status is `pending_review | submitted`; submitted responses contain no questions. Question data contains only `id`, `prompt`, and `choices`.
- `CandidateAssessmentPage` receives the loaded assessment and an `onSubmit(answers: Record<string, string>) => Promise<void>` callback. Render accessible radio groups, require one choice per question, and do not render answer keys, submitted score, or answer values in completion/error states.
- Add the public route `/assessments/:token`; on reload of a submitted token show completion confirmation without questions.

- [ ] **Step 1: Add failing component tests** for accessible answer selection, all-questions-required behavior, submit pending/error states, success confirmation without score/answer disclosure, and rendering an already-submitted state.
- [ ] **Step 2: Add failing app-route tests** for token GET, encoded-token POST with selected answers, failed-load retry, invalid-token error, and completed-token reload.
- [ ] **Step 3: Run focused tests** with `npm test -- --run src/features/assessments/AssessmentPages.test.tsx src/App.test.tsx` from `frontend`; verify new cases fail.
- [ ] **Step 4: Implement the candidate form and route.** Keep loading and request lifecycle in `AssessmentRoutePage`; keep answer selection and completeness validation in `CandidateAssessmentPage`.
- [ ] **Step 5: Run focused tests** with the same command; expect all cases to pass.
- [ ] **Step 6: Commit** as `feat: complete candidate online assessment flow`.

### Task 6: Verify the full assessment workflow

**Files:**
- No new files; verify the changes from Tasks 1–5.

**Interfaces:**
- End-to-end behavior is covered through the recruiter invite API/dashboard and candidate token route; tests use mocked email transport and do not need Resend credentials.

- [ ] **Step 1: Run backend assessment/reporting tests** with `python -m pytest tests/assessments/test_online_assessment.py tests/reporting/test_dashboard_api.py tests/notifications/test_resend.py -q` from `backend`; expect all pass.
- [ ] **Step 2: Run frontend assessment/dashboard/app tests** with `npm test -- --run src/features/assessments/AssessmentPages.test.tsx src/features/reporting/RecruiterDashboard.test.tsx src/features/reporting/RecruiterDashboardPage.test.tsx src/App.test.tsx` from `frontend`; expect all pass.
- [ ] **Step 3: Run full backend suite** with `python -m pytest -q` from `backend`; expect all tests pass.
- [ ] **Step 4: Run full frontend suite** with `npm test -- --run` from `frontend`; expect all tests pass.
- [ ] **Step 5: Run frontend production build** with `npm run build` from `frontend`; expect TypeScript and Vite to succeed.
- [ ] **Step 6: Verify `git status --short`** and stage only scoped assessment UI files plus intended code/docs changes; leave unrelated generated frontend outputs untouched and inspect the final diff before handoff.
