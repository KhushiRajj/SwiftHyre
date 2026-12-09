# SwiftHyre Production Deployment ($0 Cloudflare Pages + AWS Backend)

This setup packages SwiftHyre for a **$0 out-of-pocket** deployment using:
- **Cloudflare Pages** (`frontend/` + `frontend/functions/api/[[path]].ts`): hosts the built Vite/React SPA at `$0/mo` with unlimited static bandwidth and proxies `/api/*` to `BACKEND_ORIGIN` on the same origin (preserving `SameSite=Lax` cookies).
- **Gunicorn Flask Backend + Screening Worker + PostgreSQL 16 + Caddy** (`compose.prod.yaml` + `backend/Dockerfile` + `deploy/Caddyfile`): runs `swifthire:create_app()` with `SWIFTHYRE_ENV=production` and `python -m swifthire.screening.worker`.
- **AWS S3 Private Bucket** (`ap-southeast-2`): stores uploaded PDF CVs and applicant documents via `S3CVStorage`.
- **AWS Lightsail (`micro_3_2`, $7/mo)** in `ap-southeast-2`: covered by your AWS project's Free Plan `$100` credits (no out-of-pocket cost while credits remain, up to 6 months). Alternatively, point Cloudflare Pages `BACKEND_ORIGIN` at any free external backend (e.g., Render Free + Neon Postgres) for `$0` forever beyond the AWS credit window.

## Quick Start (Windows PowerShell)

1. **Verify AWS CLI v2 & session for profile `khushiraj`:**
   ```powershell
   .\deploy\aws\setup-aws-cli.ps1 -Profile khushiraj
   ```
   If credentials are expired, run `aws login --region ap-southeast-2 --profile khushiraj`.

2. **Provision AWS S3 + Lightsail VM + Static IP in `ap-southeast-2`:**
   ```powershell
   .\deploy\aws\provision-lightsail.ps1 -Profile khushiraj -Region ap-southeast-2
   ```

3. **Deploy SwiftHyre backend stack over SSH:**
   ```powershell
   .\deploy\aws\deploy-remote.ps1 -FrontendUrl https://swifthyre.pages.dev
   ```
   Caddy provisions automatic Let's Encrypt HTTPS for `<static-ip>.sslip.io` (or pass `-Domain api.yourdomain.com`), while `FRONTEND_BASE_URL` points to your Cloudflare Pages URL so verification and invite links land on Cloudflare Pages.

4. **Deploy the frontend + `/api/*` proxy to Cloudflare Pages ($0):**
   ```powershell
   .\deploy\cloudflare\deploy-pages.ps1 -ProjectName swifthyre
   ```
   This builds `frontend/dist`, logs into Cloudflare via `wrangler login` if needed, automatically reads `PublicIp` from `deploy/aws/state.json` to set `BACKEND_ORIGIN` (`https://<PublicIp>.sslip.io`), and deploys to `https://swifthyre.pages.dev`.

## Optional: Scheduled Restart vs. Shutdown

- **Lightsail billing note:** Stopping a Lightsail instance does **not** pause its monthly bundle charge; only deleting it stops billing.
- **Zero-downtime memory freshness (already enabled):** Gunicorn automatically recycles workers every 1,000 requests (`--max-requests 1000 --max-requests-jitter 100`).
- **Automatic container restart every 2 hours (optional):** SSH into the VM and add a root cron job (`0 */2 * * * cd /opt/swifthire && docker compose --env-file .env.prod -f compose.prod.yaml restart backend worker`).
