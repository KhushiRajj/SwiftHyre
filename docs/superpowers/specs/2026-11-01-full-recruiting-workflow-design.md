# SwiftHyre End-to-End Recruiting Workflow Design

## Intent

Complete SwiftHyre's recruiter-to-candidate workflow as a runnable prototype.
Recruiters register and verify their email, sign in, create and publish a job,
and share its public application link. Applicants submit contact details and a
PDF CV with explicit AI-screening disclosure. A background worker extracts
the CV text and asks Groq to assess it against the job description. Recruiters
review the evidence and recommendations, then choose whether to contact a
candidate by email.

The current React/Flask application already has job, application, reporting,
assessment, coding, and Resend modules, but the main business services are
in-memory, authentication skips verification, public application UI is not
wired to the API, and screening is placeholder logic. The design extends these
modules instead of replacing existing workflows.

## Goals

- Persist recruiter accounts, jobs, applications, screening results, workflow
  state, and email delivery state in a local SQLite database.
- Require verified email before recruiter login. Registration must not create
  an authenticated session or show account-created success before Resend
  accepts the verification message.
- Redirect a successfully signed-in recruiter to the recruiter workspace.
- Let a recruiter create, publish, and share a job listing.
- Let an applicant submit a PDF CV through the public job page.
- Queue CV screening durably and run it outside the web request using a
  separate worker process.
- Use Groq for structured, job-related matching results. Missing provider
  configuration, timeouts, and malformed responses must be explicit; never
  substitute a fabricated score.
- Show evidence and recommendation threshold in the recruiter dashboard.
  Matching is advisory: no automatic rejection or candidate contact.
- Let a recruiter initiate and confirm email outreach to selected candidates.
- Preserve existing online assessment invitations, coding assessments,
  recruiter decisions, reporting, and their public routes.
- Use the accepted minimal dark, responsive visual direction. The Dribbble
  hiring-dashboard search informed dashboard-card and candidate-pipeline
  patterns, without reproducing any artwork.

## Non-goals

- Candidate accounts, a candidate portal, or automatic rejection.
- Replacing Flask, React, Vite, or existing assessment/coding workflows.
- Redis, a production multi-worker queue, or a managed database.
- Production-grade resume retention administration, enterprise roles, billing,
  or analytics.
- Sending candidate emails automatically based only on an AI score.

## User-approved decisions

- **Persistence:** SQLite only for this prototype.
- **Screening:** background processing, not a blocking application upload.
- **Queue:** durable SQLite screening-job records plus a separate worker
  process. The run script starts the worker; no Redis service is added.
- **Provider behavior:** real Resend and Groq configuration is required for
  those flows; do not silently mock, skip, or report successful sends/scores.
- **Candidate outreach:** recruiter reviews recommendations and explicitly
  sends outreach.
- **Applicant disclosure:** require acknowledgement that CV text is analyzed
  by Groq for job-related fit and that the recruiter makes the final decision.
- **Visual direction:** minimal dark recruiter dashboard and focused public
  application page; responsive cards and clear score hierarchy.

## Approaches

1. **Extend the existing Flask/React application (selected).** Add durable
   persistence behind the current domain services and wire the existing job,
   application, reporting, invitation, and workflow surfaces. This preserves
   working features and keeps one source of truth for authentication and
   recruiter data.
2. **Replace the current application with a new stack.** This could unify the
   new workflow, but would duplicate existing assessment/coding behavior and
   create migration risk contrary to the requirement to maintain all
   functionality.
3. **Connect a separate ATS or recruiting platform.** This would offload
   persistence and workflow but depends on external product accounts and
   would not deliver the requested self-contained prototype.

Approach 1 is selected because it fills the current gaps with the least
behavioral disruption.

For CV execution, synchronous screening would be simpler but would make
applicant uploads wait on Groq. The selected background design accepts the
application first and reports screening state as it changes. A SQLite-backed
work table and a separate worker are chosen over Redis/RQ to keep the local
prototype's dependencies and startup requirements small. The worker is
single-instance; this is not a horizontally scalable production queue.

## Proposed user flow

### Recruiter identity

1. Registration validates input, creates a pending recruiter record, creates
   a high-entropy single-use verification token, stores only its digest and
   expiry, and sends a verification link through Resend.
2. The API response distinguishes `verification_pending` from errors.
   The UI says a message was sent only after Resend accepts it. Missing
   credentials or a provider failure is an error, not success.
3. The frontend verification route submits the token to the API. A valid,
   unexpired token marks the recruiter verified and is invalidated. The
   recruiter then signs in explicitly.
4. Login checks the password and verified state, establishes the session,
   and navigates to `/recruiter/jobs`. Unverified accounts receive a
   verification-required response with a resend option.
5. Logout and `/api/auth/me` continue to work with persisted recruiter data.

### Job and application

1. A verified recruiter creates a job, sets its description and recommendation
   threshold, saves it as draft, and publishes it when ready.
2. The recruiter workspace displays the public URL and a copy/share action.
   Only published jobs can be applied to.
3. The public job page presents the role and an application form. The applicant
   provides their name and email, uploads a PDF under the existing 10 MiB
   limit, and must acknowledge the AI-screening disclosure.
4. The backend validates the disclosure and file, stores the file in a
   private local upload directory, persists application and file metadata,
   then creates a pending screening-job record in the same logical operation.
   The API returns an accepted/pending response; the frontend reports that
   screening is in progress rather than pretending it is complete.

### Background screening and recruiter outreach

1. A separate worker claims queued records, extracts PDF text, and calls the
   configured Groq model with the job description and resume text.
2. The provider response is parsed and validated against a strict result
   shape: 0–100 score, job-related criteria with evidence, and a concise
   summary. Provider errors, timeouts, malformed JSON, or extraction failures
   persist a `screening_failed` state with a safe, retryable error.
3. The recruiter dashboard displays pending/failed/completed state, score,
   evidence, and whether the score meets the job's configured recommendation
   threshold. A recruiter can retry a failed screen. The AI score alone never
   rejects a candidate.
4. A recruiter can review an applicant and explicitly send a role-related
   outreach email through Resend. The UI shows pending/sent/failed delivery
   state and allows a safe retry. Existing assessment invitation emails stay
   available as a separate workflow.

## Data and provider boundaries

- SQLite is the system of record. Use a persistent file under the Flask
  instance directory, not `:memory:`. Add schema initialization/migrations and
  cover persistence across application instances in tests.
- Persist recruiters (including verification state), jobs and public slugs,
  applications and CV metadata, screening results, screening work items,
  workflow decisions, assessment records, and outbound email status.
- Keep CV files outside the public web root. Store only path/key, content type,
  byte count, extracted text, and status in the database; never return the
  private file path in public API responses.
- Use the existing Resend sender for verification, outreach, and existing
  assessment invitation emails. Delivery state must reflect provider
  acceptance, not guaranteed inbox delivery.
- Configure Groq using server-side `GROQ_API_KEY` and a required
  `GROQ_MODEL`. Use Groq's OpenAI-compatible API base URL
  `https://api.groq.com/openai/v1`; request structured output only where the
  configured model supports it and validate all returned fields server-side.
- Required secrets remain backend-only. Update `.env.example`, setup checks,
  and README without adding secrets. The app must report missing provider
  configuration explicitly.
- Applicant copy must disclose that CV text is sent to Groq. Send only the
  information needed for job-related matching; never ask the model to infer
  protected characteristics or use them as criteria.

## UI direction

- Keep the current dark palette and high-contrast controls, with a quiet
  recruiter navigation, compact job metrics, readable candidate cards, clear
  score/evidence hierarchy, and an obvious human-review/outreach action.
- The public job page should remain focused on role details and a short,
  mobile-friendly application form with clear PDF constraints and disclosure.
- Loading, queued, failed, retry, and sent states must be distinguishable and
  accessible. Preserve visible keyboard focus and avoid horizontal overflow.
- Reference: [Dribbble hiring dashboard search](https://dribbble.com/search/hiring-dashboard).

## Compatibility and operational behavior

- Preserve existing routes and payload behavior except where authentication
  must correctly change to verification-pending and login navigation.
- Use the existing recommendation threshold on the job as the source for
  `recommended` status.
- The run script should start the Flask API, Vite frontend, and a separate
  SQLite screening worker. It should preflight Python/Node/dependencies and
  report missing Resend/Groq settings explicitly.
- Test external integrations with fakes; automated tests must never send real
  email or call Groq. Document that a live end-to-end run requires real
  provider credentials and a verified sender address.

## Acceptance criteria

- A new account cannot log in before its verification link is successfully
  consumed; the link expires and cannot be reused.
- A Resend error never produces a success-shaped registration or outreach
  response.
- A verified recruiter remains available after app restart and is redirected
  to the recruiter job workspace after login.
- A recruiter can create and publish a job and share its public application
  link; job records survive app restart.
- The public application flow validates file and consent, stores CV privately,
  returns a queued state, and persists both application and screening work.
- The worker processes queued applications, stores validated Groq results,
  and exposes those results in the correct recruiter dashboard.
- Missing Groq configuration or provider failure produces no fake score and
  can be retried by the recruiter.
- Only recruiter-initiated outreach sends an email; delivery state is visible
  and retryable. Assessment invitations continue to work.
- Existing backend and frontend behavior tests continue to pass, with new
  focused tests for the full flow, persistence, provider failures, and
  responsive/auth navigation behavior.
- `README.md` documents local setup, required environment variables, worker
  startup, provider configuration, and the prototype's AI/privacy limitations.

## Left to the builder

- Choose the simplest database access/migration pattern consistent with the
  current Flask extension points and test setup.
- Select a currently supported Groq model through required configuration;
  do not hard-code an assumed model that may be retired.
- Choose a maintained PDF text-extraction dependency and test against real
  text PDFs plus encrypted/unreadable files.
- Define safe queue claiming, stale-job recovery, bounded retries, and
  transaction boundaries for a single local worker.
- Keep API/UI error states useful without exposing provider secrets, private
  CV content, or internal exception details.
