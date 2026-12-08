# SwiftHyre

SwiftHyre is a hiring platform with recruiter and applicant accounts, verified
email, resume screening, external coding assessments, and HR voice interviews. Local development
stores service data and uploaded CVs in `backend/instance/swifthire.sqlite3` so
they survive backend restarts. This local setup is intended for development,
not production deployment.

See [the implementation status](docs/IMPLEMENTATION_STATUS.md) for a code-based
summary of implemented features, current limitations, and remaining work. The
dated plans under `docs/superpowers/plans` are historical proposals; their
unchecked boxes are not a current feature checklist.
See [AI model options](docs/AI_MODEL_OPTIONS.md) for the current HR and voice
model recommendation and provider data-use notes.

## Local development

On Windows, run `run.bat` from the repository root to start the backend,
screening worker, and frontend in separate terminal windows. It creates the Python virtual
environment and installs missing dependencies on first run. Python 3.11 and
Node.js 18 or newer are required. If a root `.env` file exists, the launcher
loads its variables for the application processes.

The local `run.bat` launcher enables email test mode by default. Messages are
captured in the app's **Email test inbox** at `/dev/email-outbox`; no email
provider is contacted. Set `EMAIL_TEST_MODE=false` in `.env` to use Brevo
instead. The local email inbox endpoint is available only from localhost.

### Backend

```bash
cd backend
python -m venv .venv
. .venv/bin/activate  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e . pytest
python -m pytest tests/test_health.py -q
```

### Frontend

```bash
cd frontend
npm install
npm test -- --run
```

### Local data

```bash
Copy-Item .env.example .env
```

SwiftHyre currently uses SQLite for local persistence. The PostgreSQL service in
`compose.yaml` is not connected to the application yet. Set
`SWIFTHYRE_DATA_PATH` to change the SQLite database location.
Candidate CVs and applicant documents are stored outside the web root under
`backend/instance/private_uploads` by default. Set `SWIFTHYRE_CV_UPLOAD_PATH`
and `SWIFTHYRE_DOCUMENT_UPLOAD_PATH` to move those directories.

### Provider configuration

`BREVO_API_KEY` and `BREVO_FROM_EMAIL` must be configured in the root `.env`.
Create the API key in Brevo, register and verify the sender address, then set
`BREVO_FROM_EMAIL` to that address (for example,
`SwiftHyre <hiring@yourdomain.com>`). Brevo requires a registered, verified
sender; domain authentication is recommended for reliable delivery. Registration
verification, shortlist, and HR interview emails all use this sender. Restart
`run.bat` after changing `.env`.

Resume screening and HR interview generation use Groq's OpenAI-compatible chat
completions API. Set `GROQ_API_KEY` in the root `.env`; the default endpoint is
`https://api.groq.com/openai/v1/chat/completions` and the default model is
`openai/gpt-oss-120b`. Override `SWIFTHYRE_MODEL_ENDPOINT` or
`SWIFTHYRE_MODEL_NAME` only when selecting another compatible endpoint or model.
Model output is a review aid; recruiters should check its evidence and the
original CV. Screening sends extracted CV text and the job description to Groq.
The HR round uses this model endpoint to draft role-related questions and
summarize job-related evidence. See
[AI model options](docs/AI_MODEL_OPTIONS.md) for provider and data-use notes.

The live HR voice interview uses Gemini Live. Set `GEMINI_API_KEY` to
enable it. Use a paid provider tier with appropriate data-processing terms for
candidate information; the candidate must consent before audio streaming starts.

### Hiring workflow

1. Create a recruiter account at `/auth`, verify the email link, then sign in.
2. Create a job with a complete description, external coding-assessment URL,
   `coding_assessment,coding_assessment_2,hr_round` stages, and a pass threshold.
3. Candidates use `/auth` to create an applicant account, verify their email,
   then apply from the published job page with a PDF CV. They can track progress
   in **My applications**.
4. On the job's **Applications** page, run **Screen all CVs**. Review each saved
   AI score and evidence, then send the shortlist email to eligible candidates.
5. Candidates complete the coding rounds. When round 2 reaches the pass
   threshold, SwiftHyre generates HR questions and emails a private seven-day
   live voice interview link automatically. A below-threshold score triggers an
   automatic rejection and rejection email.
6. Candidates consent before Gemini Live processes audio. The configured
   Groq-compatible model evaluates the submitted transcript against job-related
   evidence for recruiter review. Raw audio is not stored.
7. The recruiter reviews the HR evidence and makes the final selection or
   rejection. The decision sends an acceptance or rejection email through
   the configured sender. If delivery fails, the recruiter can retry from the
   candidate review page.

Email delivery requires a verified configured sender. If email delivery or AI
configuration fails, the affected action reports the failure and can be retried.

## Coding assessment execution

The older in-platform coding challenge API is still available for existing
challenges. The recruiter-facing hiring pipeline uses the external assessment
link configured on the job and records the result entered by the recruiter.
Candidate code sent through the older API is handled by OnlineCompiler.io, not
executed in the Flask process. Its REST API key must remain server-side.

Recruiters can sign in or register at `/auth`, then use the challenge editor at
`/recruiter/jobs/<job-id>/coding-challenges`. Candidates can open
`/jobs/<public-job-slug>/coding-challenges`, choose a challenge, and enter the
coding-assessment token from their invitation. During Vite development, `/api`
requests are proxied to the Flask server at `http://127.0.0.1:5000`.

As checked on 2026-10-30, OnlineCompiler.io's official pages state that its Free
plan includes 100,000 runs per month and commercial use. Its API documents a
100 KB source/input limit, up to 30 seconds per run, 512 MB memory, and 46
language runtimes. This adapter currently maps Python, JavaScript, TypeScript,
Java, C, C++, C#, Go, Rust, PHP, and Ruby. SwiftHyre limits a challenge to eight
private cases; each private case is a separate API run.

References: [API authentication and endpoints](https://onlinecompiler.io/docs),
[execution limits and usage](https://onlinecompiler.io/docs/limits),
[compiler IDs](https://onlinecompiler.io/docs/compilers), and
[sandbox and data handling](https://onlinecompiler.io/security).

The provider states that execution history includes submitted code, input,
output, errors, timing, API key, and client IP. Obtain appropriate candidate
disclosure/consent and review the provider's current retention and privacy terms
before production use. Provider access and the no-cost allowance have not been
smoke-tested from this repository because no API key is configured.

## Assessment invitations

Online quiz and coding assessment invitations use the app's configured email
sender: local email test mode by default in `run.bat`, or Brevo when
`EMAIL_TEST_MODE=false`. Configure `BREVO_API_KEY` and `BREVO_FROM_EMAIL` as
described above. `FRONTEND_BASE_URL` is used to build candidate links and
defaults to `http://localhost:5173` for local development.

The recruiter dashboard reports success only after the configured sender
accepts the email request. Provider acceptance does not guarantee inbox
delivery. Automated tests use controlled transports and do not send real email.
