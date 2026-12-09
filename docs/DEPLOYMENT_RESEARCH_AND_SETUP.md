# SwiftHyre Deployment Research & Setup Checkpoint

*Saved on 2026-12-09.*

---

## 1. Codebase Deployment Readiness (Observed)

- **Backend (`backend/pyproject.toml`):** Lightweight Python `>=3.11` Flask app (`Flask`, `gunicorn`, `pypdf`, `psycopg[binary]`, `boto3`). No heavy local ML, OCR, or headless browser dependencies (~50–150 MB RAM footprint).
- **Database & Queue (`backend/src/swifthire/__init__.py`, `postgres_persistence.py`):** Automatically switches from SQLite to `PostgresStateStore` + `PostgresScreeningQueue` (`FOR UPDATE SKIP LOCKED`) when `DATABASE_URL` is set, and clears cached `*_service` instances per request via `teardown_appcontext`.
- **Object Storage (`backend/src/swifthire/storage/__init__.py`, `s3.py`):** Automatically switches from local disk to `S3CVStorage` when `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, and `S3_SECRET_ACCESS_KEY` are set. For standard AWS S3, set `S3_ENDPOINT_URL=https://s3.<region>.amazonaws.com`.
- **Production Hardening (`backend/src/swifthire/__init__.py`):** `SWIFTHYRE_ENV=production` enforces a non-default `SECRET_KEY`, enables `ProxyFix`, sets `SESSION_COOKIE_SECURE=True`, `HTTPONLY=True`, `SAMESITE='Lax'`, HSTS, and serves `GET /api/health` (`200 {"status": "ok"}`).
- **Frontend (`frontend/package.json`):** React 18 + TypeScript + Vite 5 static SPA (`npm run build` -> `frontend/dist`).
  - Makes relative `/api/...` calls with `SameSite=Lax` cookies and no CORS configured, so production should serve the SPA and `/api/*` under the **same origin** (reverse proxy).
  - Uses `window.history.pushState` routing, so the static server must rewrite unknown non-API paths to `/index.html`.
  - Live HR voice interviews connect directly from the browser to Gemini Live via `@google/genai` using an ephemeral token minted by `POST /api/hr-interviews/<token>/session` (no backend WebSockets needed; requires HTTPS in production for browser microphone access and `SESSION_COOKIE_SECURE=True`).
- **Async Worker (`backend/src/swifthire/screening/worker.py`):** CV screening jobs enqueue into `screening_jobs` and require a worker process (`python -m swifthire.screening.worker`) so jobs do not remain `queued`.

---

## 2. Zero-Cost & AWS Hosting Research Summary

### Pure $0 Hosting Landscape (Without AWS Credits)
- **Frontend:** Cloudflare Pages (free, unlimited static bandwidth, commercial use allowed, no card) or Vercel Hobby (free, 100 GB/mo, strictly non-commercial).
- **Postgres DB:** Neon Free (1 GB/project, does not pause permanently—scales to zero after 5 min idle and wakes in milliseconds) or Supabase Free (500 MB DB + 1 GB storage, pauses after 7 days of inactivity without traffic/ping).
- **Object Storage:** Backblaze B2 (10 GB free, S3-compatible, no card for private buckets), Cloudflare R2 (10 GB free, zero egress, card/PayPal required), or Supabase Storage (1 GB, 7-day pause rule).
- **Backend Compute:** Truly 24/7 non-sleeping free backends without a card are effectively unavailable:
  - **Render Free** (no card, 750 hrs/mo, 5 GB/mo bandwidth): sleeps after 15 min idle (~30–60s cold start; mitigable with external `/api/health` pings).
  - **Koyeb Free** (512 MB RAM, sleeps after 1 hr idle, requires card + $29 pre-auth hold).
  - **Leapcell Free** (<250 ms cold start, serverless limits/timeouts).
  - **Google Cloud Run** (2M req/mo free, card required; `min-instances=1` is not free).
  - **Oracle Cloud Always Free** (true 24/7 Arm VM, strict card verification, idle reclamation risk).
- **External APIs ($0 tiers):** Brevo (300 emails/day) / Gmail SMTP; Groq (1,000–14,400 req/day depending on model); Gemini AI Studio free tier (note `docs/AI_MODEL_OPTIONS.md` data-use caveat for real candidate audio).

### AWS $100 Credit Model & Service Comparison
- **AWS Credit Program:** New accounts receive **$100 in credits** upfront (plus up to **$100** more via onboarding tasks). On the **AWS Free Plan**, credits apply for up to **6 months** (or until balance reaches $0), after which resources stop unless upgraded to a Paid Plan.
- **Options Evaluated:**
  1. **Amazon Lightsail (`micro_3_0` $7/mo or $5/mo bundle) + Docker Compose + AWS S3 *(Selected)*:** Predictable flat pricing including SSD, static IPv4, and 1–2 TB transfer. Runs Caddy + Gunicorn + Worker + Postgres in Docker for ~$5–$8/mo total, 24/7 with zero cold starts, and stays 100% portable off AWS. **Important catch:** stopping a Lightsail instance does *not* pause monthly billing (only deleting stops charges).
  2. **AWS EC2 (`t4g.micro`):** ~$6.13/mo compute only, rising to ~$12–$20+/mo with EBS + public IPv4 ($0.005/hr), or ~$27–$35+/mo with RDS. Stopping EC2 *does* pause hourly compute charges (relevant only if intentionally powering off on a schedule).
  3. **App Runner / ECS Fargate + ALB + RDS:** AWS ended new customer onboarding for App Runner in early 2026 (~$25–$35+/mo); ECS Fargate + ALB + RDS runs ~$50–$75+/mo.

---

## 3. Files Added & Updated So Far

- **Updated:**
  - `backend/pyproject.toml` — added `gunicorn>=23.0.0`
  - `.gitignore` — added `!.env.prod.example`, `deploy/aws/.keys/`, `deploy/aws/state.json`, `*.pem`, `*.key`
- **Created:**
  - `backend/Dockerfile` & `backend/.dockerignore` — Python 3.11-slim non-root Gunicorn image with `/api/health` check and worker recycling (`--max-requests 1000`)
  - `frontend/Dockerfile` & `frontend/.dockerignore` — multi-stage Vite build served by `caddy:2-alpine`
  - `deploy/Caddyfile` — same-origin `/api/* -> backend:5000` reverse proxy, SPA fallback (`try_files {path} /index.html`), automatic HTTPS via `$SITE_ADDRESS`
  - `compose.prod.yaml` — production stack (`postgres`, `backend`, `worker`, `caddy`) with `restart: unless-stopped` and healthchecks
  - `.env.prod.example` — production environment template
  - `deploy/aws/setup-aws-cli.ps1` — AWS CLI v2 install & auth check
  - `deploy/aws/provision-lightsail.ps1` — provisions private S3 bucket, scoped IAM user, SSH key, Lightsail Ubuntu 24.04 VM (with Docker + 1 GiB swap), firewall ports, and static IP
  - `deploy/aws/deploy-remote.ps1` — generates `.env.prod`, uploads bundle via `scp`, runs `docker compose --env-file .env.prod -f compose.prod.yaml up -d --build`, verifies `/api/health`
  - `deploy/README.md` — deployment instructions and scheduled restart/shutdown notes

---

## 4. Verification State

- **Passed:**
  - `backend\.venv\Scripts\python.exe -m pytest backend\tests\test_health.py backend\tests\test_production_config.py backend\tests\test_postgres_app_wiring.py backend\tests\test_postgres_persistence.py backend\tests\test_s3_storage.py -q` -> **23 passed**
  - `frontend` `npm run build` (`tsc -b && vite build`) -> **passed** (`dist/` built in 13.35s)
  - PowerShell parser validation on `setup-aws-cli.ps1`, `provision-lightsail.ps1`, and `deploy-remote.ps1` -> **passed**
- **Pending (Blocked by Sandbox / Needs Local Terminal + Credentials):**
  - Installing AWS CLI v2 via `winget` (`winget.exe` could not run inside the sandbox)
  - Validating `docker compose -f compose.prod.yaml config` outside sandbox (`C:\Users\khush\.docker\config.json` access denied inside sandbox)

---

## 5. Exact Next Steps to Complete Deployment

Run these from a normal Windows PowerShell terminal in the repo root:

1. **Install & authenticate AWS CLI:**
   ```powershell
   .\deploy\aws\setup-aws-cli.ps1
   aws configure
   ```
2. **Provision AWS S3 + Lightsail VM:**
   ```powershell
   .\deploy\aws\provision-lightsail.ps1 -Region us-east-1
   ```
3. **Deploy SwiftHyre:**
   ```powershell
   .\deploy\aws\deploy-remote.ps1
   ```
   *(Uses `<static-ip>.sslip.io` for automatic HTTPS unless `-Domain yourdomain.com` is passed; review API keys in `.env.prod` after generation.)*
4. **Confirm 2-hour schedule intent:** Decide between zero-downtime Gunicorn/container restarts (already configured via `--max-requests`) vs. switching to EC2 if you actually want scheduled power-off every 2 hours.
