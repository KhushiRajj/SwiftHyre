# SwiftHyre implementation status

This is the current feature-status reference, based on the implementation in `backend/src/swifthire` and `frontend/src`. The dated files in `docs/superpowers/plans` are historical implementation plans: their checkboxes were not maintained as features were built, so an unchecked item does not mean the feature is missing. Read this page together with the README for the current local workflow.

## Implemented

| Area | Current implementation | Notes |
| --- | --- | --- |
| Accounts | Recruiter and applicant registration, email verification, login, and applicant application history | Verification secrets are stored as SHA-256 digests; local email test mode captures messages in `/dev/email-outbox`, and configured sending supports Brevo or SMTP (including Gmail). |
| Account security | Password reset by one-hour, single-use emailed link; auth endpoint throttling; no-store auth responses and security headers | Reset tokens are stored as SHA-256 digests. Rate-limit counters are process-local and need a shared store for multi-worker deployments. |
| Jobs | Recruiter job creation/editing, publication, public job pages, configurable stages and thresholds | PostgreSQL in `compose.yaml` is not connected. |
| Applications | Public applications with PDF CV uploads and recruiter-only CV review/download | Upload bytes are stored in private local files; database records contain opaque object keys and metadata. |
| CV screening | PDF text extraction and Groq-backed resume matching with recruiter-visible evidence and retryable failure states | Recruiter action enqueues durable SQLite work; run.bat starts a separate worker. AI output is advisory. |
| Workflow | Candidate stage tracking and reporting; coding round 2 threshold automatically advances passing candidates to HR or rejects and emails failing candidates | Recruiters make the final selection decision after HR review. |
| Coding | External coding-assessment links with recruiter-recorded results, per-candidate/per-round assessment briefs (level, DSA topics, difficulty, resume points, technologies), plus the legacy in-platform challenge and OnlineCompiler.io execution flow | External-link workflow is the main pipeline. Provider create/result API integration awaits the product owner’s endpoint docs. |
| Online quiz | Assessment invitations through the app's configured sender, one-time candidate quiz submission, and recruiter-visible status/results | Local test mode captures mail; Brevo is used when email test mode is disabled. Provider acceptance is not inbox delivery. |
| HR round | A passing coding round 2 score automatically advances the candidate, generates role-related questions, and emails a seven-day link for a consent-based Gemini Live interview; a failing score automatically rejects the candidate and sends the rejection email | The configured Groq-compatible model scores transcript evidence for recruiter review. Transcript is stored; raw audio is not. The recruiter makes the final selection decision. |
| Final outcome emails | A coding round 2 failure sends a rejection email automatically; the recruiter's final selection or rejection after HR review sends the corresponding outcome email; failed messages can be retried from candidate review | Model recommendations do not decide final hiring. Uses the configured local test inbox, Brevo, or SMTP sender. |
| Frontend | Recruiter and candidate portals, responsive light/dark theme, Segoe UI typography, reduced-motion-aware GSAP transitions, auth modal, and candidate/recruiter landing paths | Gmail SMTP can be selected with `SMTP_HOST=smtp.gmail.com`; set `EMAIL_TEST_MODE=false` and use a Google App Password. See README for setup. |

## Persistence and operational limits

The application persists service data to SQLite. A versioned migration moves legacy snapshots out of `service_state` into independently updated `service_records` rows grouped by service collection. Saves are transactional, use WAL for file databases, and write only records changed by that process. Recruiter stage changes and their decision history now commit together. Conflicting edits to the same record return HTTP 409 and discard affected stale service caches; a backup helper is available. Record payloads are still JSON, and the service layer still keeps in-memory maps. This reduces whole-snapshot clobbering but is not the normalized domain schema or query/repository layer needed for a production multi-worker system. Screening tasks use a transactional queue table in the same database. CVs and applicant documents now live in private filesystem directories, and legacy base64 uploads are migrated to disk when the corresponding service loads. Production still needs managed encrypted object storage and tested backup/retention procedures.

Provider-backed features need credentials and verified sender setup. The local launcher defaults to email test mode. Provider acceptance, real inbox delivery, production deployment, and external coding-provider access have not been end-to-end verified from this repository.

## Remaining feature work

### Planned product features

1. **Coding assessment provider API integration.** The current flow uses a job-level external URL and recruiter-entered score. A recruiter-configurable assessment creation/result API adapter is waiting on the provider endpoint documentation from the product owner.
2. **Validate and harden live voice.** The HR voice path uses consent-based Gemini Live and still needs browser/provider testing, reconnect and interruption handling, session lifecycle review, and production privacy validation.
3. **Share auth rate limits across workers.** Current limits protect each backend process independently; use Redis or another shared atomic store when deploying multiple workers/instances.

### Engineering work before production use

1. **Finish production persistence.** The migration and transactional per-record storage are in place, but replace JSON entity payloads with domain columns/repositories, add foreign keys and cross-entity transactions, define retention and restore procedures, and decide whether to connect PostgreSQL or keep SQLite. PostgreSQL is currently unconnected.
2. **Complete deployment and provider validation.** Configure production secrets, domains, HTTPS/session settings, storage, monitoring, backups, and consent/privacy handling. Smoke-test provider integrations with approved test accounts; do not send real CV data until data-processing requirements are addressed.
3. **Reconcile old plans with the shipped design.** Older plans mention PostgreSQL, Mailpit, Cloudinary/MinIO, and a live voice provider; these are proposals, not current integrations. The README and this status page describe the current implementation.
4. **Review frontend dependency audit.** The last npm install reported 7 dependency advisories (3 moderate, 2 high, 2 critical); review and resolve them without breaking the supported frontend build.

## Status verification

Last checked 2026-12-06: frontend production build passed; backend auth tests passed (5); focused auth UI tests passed (2). The full frontend suite reported 42 failures and 24 passes across 12 files, including CV-upload label and recruiter-dashboard action assertions; it needs suite-wide repair. HR voice and acceptance-email changes added 2026-12-07 have not been run through tests or provider/browser smoke checks. Gmail delivery and production browser/provider paths have not been smoke-tested.
