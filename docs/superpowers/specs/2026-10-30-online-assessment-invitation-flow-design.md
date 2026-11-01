# Online Assessment Invitation Flow Design

## Intent

Complete the recruiter-to-candidate online assessment journey in SwiftHyre. Recruiters should be able to invite a candidate from the existing job results dashboard, candidates should be able to complete the existing multiple-choice quiz from a private emailed link, and recruiters should see the delivery state and submitted score in the dashboard.

## Goals

- Offer an online-assessment invitation in context on each eligible candidate's dashboard card.
- Deliver a real email using the Resend API; never report success when delivery did not occur.
- Let a candidate load the quiz using the private invitation token, select one answer per question, and submit once.
- Keep answer keys and candidate answers private; show candidates a completion confirmation, not the score or correct answers.
- Show accurate invite and assessment states to the recruiter, including failed delivery and submitted score.
- Keep the candidate's completed state understandable on page reload without allowing another submission.
- Validate the end-to-end flow with frontend and backend tests, including delivery failures.

## Non-goals

- Recruiter-authored questions, answer keys, quiz lengths, timers, or custom scoring.
- Sending coding assessment or voice interview invitations. The existing invite endpoint currently creates the online quiz for any stage name; this flow supports only `online_assessment`.
- Replacing the in-memory service storage with durable persistence.
- Changing recruiter decision or stage-transition rules.
- Displaying answer keys, candidate answer selections, or raw private artifacts to recruiters or candidates.
- Real email delivery during automated tests; tests will use a controlled sender/HTTP transport.

## Anti-goals

- A local stub or missing provider configuration must not produce a success-shaped “sent” state.
- A failed email must not be presented as a completed recruiter decision or a submitted assessment.
- Reopening or resubmitting a completed token must not permit a second score submission.
- Invite and candidate flows must not expose answer keys or submitted answer maps.

## Current state

- `AssessmentEditor` is a stage selector with an inert invite button; `CandidateAssessmentPage` displays questions but has no answer inputs or submission lifecycle.
- Assessment backend routes already create a shuffled ten-question quiz, send an invitation through `ResendEmailSender`, retrieve questions without answer keys, and score submitted answers.
- `ResendEmailSender` is a local stub that returns `sent` without contacting Resend. The invite route constructs it directly and emails a token rather than a candidate URL.
- The recruiter dashboard already has per-candidate stage result states and an invitation-state section, but has no invite action and currently reports every notification as `not_applicable`.
- The React app does not have a candidate assessment-token route.
- Assessment and workflow services are in-memory. This work preserves that existing limitation.

## Approaches

1. **Invite inline on the recruiter results dashboard (selected).** Add an online-assessment action and its status to the existing candidate card, use the existing invitation API, and add the candidate token route. This keeps recruiter work beside candidate results and completes the intended journey with minimal new navigation.
2. **Create a separate recruiter assessment page.** This separates invite controls but adds a page and navigation without providing additional assessment authoring or behavior; it would divide the existing review workflow.
3. **Use a copy-link-only invitation flow.** This is smaller but does not meet the requested real email delivery and leaves recruiters to deliver tokens themselves.

The user selected approach 1 and explicitly chose real Resend delivery. No quiz-authoring or unsupported stage behavior is included.

## Experience and behavior

### Recruiter

- On each eligible candidate card, show an online-assessment invite action when the application is at the `online_assessment` stage and has no successfully delivered invitation or submitted quiz.
- Confirm before sending to reduce accidental emails. While sending, disable duplicate submissions and show progress.
- On success, show that Resend accepted the email request and refresh dashboard results. Do not claim inbox delivery. A failed request is visible with its error and a retry action; retry creates a fresh token and invalidates the previous invitation token.
- Show a submitted quiz's score and completion state in the existing stage results. Do not expose individual answers or answer keys.
- Do not show online-quiz invitation controls for coding or voice stages.

### Candidate

- Open `/assessments/<token>` from the invitation email. Load the quiz from the existing token API.
- Render all questions with accessible, mutually exclusive radio choices and a required response for each question. Submission remains disabled until all questions have an answer.
- Show loading, invalid/expired link, retryable request errors, submitting, and completed states.
- After successful submission, show a neutral confirmation. Do not reveal the score, correct answers, or submitted answer map.
- A completed token remains in a completed state on reload; it cannot be submitted again.

## Email and configuration

- Replace the Resend stub with an HTTP implementation of Resend's email API, using the existing Python runtime and standard library rather than adding a dependency.
- Keep `RESEND_API_KEY` server-side and add `RESEND_FROM_EMAIL` for a verified sender. Configure `FRONTEND_BASE_URL` to construct the candidate URL; provide a localhost development default, and document production configuration.
- Send a clear subject and message containing the job/assessment context and absolute candidate URL. Do not include answer data or other private records.
- Missing configuration, provider rejection, timeout, or transport failure must result in an explicit failed delivery state that the recruiter can retry. A successful response means Resend accepted the request, not that the recipient's inbox received it. Do not log the API key or treat failure as sent.
- Use a finite HTTP timeout and test success, provider error, and transport error paths with a mock transport. No live provider request is made by tests.

## Data and API behavior

- Restrict invitation creation to the online-assessment stage and validate that the application belongs to the recruiter-owned job and is eligible for that stage.
- When retrying an invitation, revoke any prior unsuccessful or uncertain invitation token for that application and stage before issuing its replacement. Only the newest token remains usable.
- Preserve the existing one-time token and server-side scoring model. Validate submitted answers against the quiz's question IDs and choices and require all questions before scoring; malformed, incomplete, duplicate, or already-consumed submissions return explicit errors without changing the score.
- The candidate read response excludes answer keys. A consumed token can return only a completed status on GET; it must not return questions, answers, or score.
- Invitation tokens do not expire based on time; they remain valid until submitted, revoked by a retry, or invalidated by a backend restart.
- Include invitation status for the online-assessment stage in recruiter reporting, distinguishing no invitation, accepted by Resend/pending, failed request, and submitted. Use the existing dashboard stage-results contract and refresh it after invite or submission.
- Do not return or render the answer key or candidate answers in recruiter-facing API data.

## Constraints and implementation calls

- Reuse existing Flask, React, `requestJson`, assessment models/services, and dashboard route. No new framework or package is needed.
- Email credentials are supplied by the deployment environment, never committed to source control or shared in chat.
- The chosen delivery provider is Resend. A verified sender address and provider account are operator responsibilities.
- The user has not supplied real production credentials; tests and local UI must work with a mock sender, while real delivery requires environment configuration.
- “Sent” represents Resend accepting the request; webhook-based inbox delivery tracking is out of scope.
- Assessment tokens have no time-based expiry. A retry revokes the prior token; a submitted token remains unusable.
- The in-memory assessment lifetime remains unchanged: a backend restart invalidates outstanding invitation tokens and results.
- Builder decision: use `urllib.request` with a finite timeout for Resend transport to avoid an HTTP dependency.

## Verification

- Backend: route/service tests for eligible and ineligible invite requests, ownership, real email URL construction, missing configuration, Resend success/failure/timeout, answer validation, answer-key privacy, score accuracy, and single-use completion.
- Frontend: tests for dashboard invite confirmation/progress/success/failure/retry and refresh; candidate token loading, accessible answer selection, incomplete-submit prevention, success, failure/retry, and completed-on-reload behavior.
- Run backend assessment/reporting tests and frontend assessment/dashboard/app tests; then run the full backend and frontend suites if targeted tests pass.
- Real delivery is verified only when a configured Resend account and verified sender are available; automated tests must not send email.
