# SwiftHyre Platform Workflow & Feature Guide

This document summarizes the current end-to-end architecture, portal isolation, hiring pipeline stages, integrations, and troubleshooting workflows implemented across `backend/src/swifthire` and `frontend/src`.

## 1. Portal Separation & Routes

SwiftHyre isolates recruiter and candidate workspaces cleanly with separate entry points, role-locked sign-in/sign-up, session guards, and shells:

- **Landing page**: `/` — Viewport-fit dual-portal entry point linking to the Recruiter and Candidate portals.
- **Recruiter portal**: `/recruiter` (sign-in at `/recruiter/login`)
  - Enforced by `RecruiterPortalGuard` and `expected_role: "recruiter"` on `POST /api/auth/login`.
  - Unauthenticated access renders the recruiter authentication view inline rather than redirecting away.
  - Signing in while a candidate session is active opens an in-place account-switch dialog.
  - The sidebar displays the recruiter's **Company name** (`Recruiter.company_name`, falling back to the latest job's `company_name` or recruiter name in `GET /api/auth/me`) along with company initials.
  - Project routes: `/recruiter/jobs`, `/recruiter/jobs/new`, `/recruiter/jobs/:jobId/edit`, `/recruiter/jobs/:jobId/dashboard`, `/recruiter/jobs/:jobId/screening`, `/recruiter/jobs/:jobId/coding`, `/recruiter/jobs/:jobId/coding-2`, `/recruiter/jobs/:jobId/hr-round`, and `/recruiter/jobs/:jobId/rejected`.
- **Candidate portal**: `/applicants` (sign-in at `/applicants/login`)
  - Minimal navigation bar (`CandidateShell`) containing only the **SwiftHyre** brand lockup and **Log out**.
  - Public job listings (`/jobs/:slug`) and candidate application/status tracking.

## 2. Hiring Pipeline & Decision Workflow

1. **Application & CV Extraction**
   - Candidates upload a PDF CV (private local storage or S3) and apply to published jobs.
   - Recruiters run **Extract CV data** (`POST /api/recruiter/jobs/:jobId/applications/extract`) before screening.
2. **AI CV Screening & Eligibility Notification**
   - **Run AI screening** enqueues background work (`screening/worker.py`).
   - Screening threshold (`CV_SCREENING_THRESHOLD`) defaults to `75%`; Cloud AI calls (`Groq` / configured OpenAI-compatible provider) include an explicit `User-Agent: SwiftHyre/1.0` header and log non-secret diagnostic failures.
   - Candidates who qualify show a **Send eligibility email** action (`POST /api/recruiter/jobs/:jobId/applications/:applicationId/eligibility-email`).
3. **PlayLogix Coding Rounds (`coding_assessment`, `coding_assessment_2`)**
   - Default pass threshold (`recommendation_threshold`) is `60%`.
   - Recruiters configure `Difficulty Level` (`easy`, `medium`, `hard`), `DSA Questions` (`1–10`), and `Include Aptitude`, then generate and email the PlayLogix assessment link via `PlaylogixClient` (`mock` or `live` mode).
   - **Sync Playlogix Results** (`POST .../playlogix/sync`) or webhook (`POST /api/public/coding/playlogix/webhook`, deduplicated by `provider_assessment_id`) saves the score. A passing round 2 score automatically advances to HR, generates questions, and emails the candidate a private voice-interview link. A failing score automatically rejects the candidate and sends the rejection email.
4. **HR Round**
   - Candidates who pass coding round 2 complete a consent-based Gemini Live interview. Groq-compatible model output summarizes job-related transcript evidence for recruiter review; recruiters retain the final selection decision.
5. **Rejection Workflow**
   - Rejecting a candidate (`POST /api/recruiter/jobs/:jobId/applications/:applicationId/decisions` with `decision: "reject"`) automatically:
     - Updates `status = "rejected"`, `current_stage = "rejected"`, and records `rejected_stage`.
     - Sends a rejection email through the configured `email_sender` (with a **Retry rejection email** endpoint at `POST .../rejection-email` if delivery fails).
     - Removes the candidate from active stage tabs (`CV screening`, `Coding round 1`, `Coding round 2`, `HR round`), active dashboard lists/grids, and the **Full modal** candidate cycle.
     - Displays rejected candidates exclusively in red in the **Rejected** tab (`/recruiter/jobs/:jobId/rejected`), while updating active vs. rejected counts across phase tabs, dashboard header counters, and KPI cards.
   - Late screening worker syncs do not overwrite finalized `rejected` or `accepted` statuses.

## 3. Recruiter Project Dashboard & Project Management

- **Collective KPI Statistics (`Chart.js`)**: [DashboardKpiSection.tsx](../frontend/src/features/reporting/DashboardKpiSection.tsx) renders summary KPI cards (**Total applicants**, **Active pipeline**, **Selected**, **Rejected**, and **Avg CV / Coding**) alongside a Chart.js **Pipeline Distribution** bar chart and **Outcome Breakdown** doughnut chart.
- **View Modes**: [RecruiterDashboard.tsx](../frontend/src/features/reporting/RecruiterDashboard.tsx) provides **Grid view**, **List view**, and **Full modal** switching (with Previous/Next navigation and candidate selector scoped to active candidates).
- **Remove Project**: `DELETE /api/recruiter/jobs/:jobId` removes a job project along with its associated applications, stored CVs, workflow decisions, assessments, and coding records. Accessible from `/recruiter`, `/recruiter/jobs`, and the Job Project header.

## 4. Email, Configuration & Logs

- **Email Delivery**: Supports `EMAIL_TEST_MODE=true` (local dev outbox), `SmtpEmailSender` (e.g., Gmail SMTP STARTTLS/SSL with App Password via `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`), and `BrevoEmailSender`.
- **PlayLogix Configuration**: Controlled by `PLAYLOGIX_MODE` (`mock` or `live`), `PLAYLOGIX_BASE_URL`, `PLAYLOGIX_API_KEY`, `PLAYLOGIX_FORMAT`, `PLAYLOGIX_CALLBACK_URL`, and `PLAYLOGIX_WEBHOOK_SECRET` in `.env` (never committed).
- **Persistent Rotating Logs**: Application logs write to `backend/instance/logs/swifthire.log` (up to `2 MB` per file, `3` backups) without logging API keys, tokens, or SMTP passwords.
- **Launcher**: `run.bat` boots the backend Flask API, screening worker (`backend\.venv\Scripts\python.exe`), and Vite dev server (`http://localhost:5173`).
