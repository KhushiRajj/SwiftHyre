# SwiftHyre ↔ PlayLogix assessment API

This guide describes the live PlayLogix provider API for SwiftHyre integrations. PlayLogix uses REST with JSON; SOAP is not supported.

## Environments

| Environment | Base URL | Status |
|---|---|---|
| Production | `https://playlogix-rohit.duckdns.org/api/integrations/v1` | Live |
| Sandbox / staging | — | Not provisioned |

Candidate assessment links use `https://play-logix.vercel.app`. Each partner receives a separate API key from a PlayLogix administrator. Do not put keys in browser code, source control, or logs.

## Authentication and format

SwiftHyre server-to-server requests use the PlayLogix API key:

```http
Authorization: Bearer <PARTNER_API_KEY>
Accept: application/json
Content-Type: application/json
```

Create and result-pull endpoints require this key. Candidates must register or sign in with a verified PlayLogix account to open the assessment. The partner API key is never used in the candidate browser.

Partners use this documented PlayLogix API to create assessments and fetch results. PlayLogix evaluates coding submissions through its internal Judge0 service. Partner keys do not grant direct access to Judge0, and Judge0 credentials or service URLs must not be shared with partners.

## Partner API keys, request limits, and expiry

An administrator provisions and manages partner credentials in the authenticated PlayLogix admin UI at `/admin` → **Partner API Tokens**. The backend checks the signed-in user's `admin` role for every management operation.

Create one key per partner. Set a total authenticated request limit and an expiration date when creating it. The plaintext key is displayed once; copy it and deliver it to that partner through a secure channel. PlayLogix stores only a SHA-256 hash. The admin page lists the key prefix, creator, creation and expiry dates, usage, last use, and status. An admin can change a key's request limit or expiry, or revoke it immediately. A revoked key cannot be re-enabled; create a replacement key if needed.

Usage counts each request authenticated with that partner key to `POST /assessments` or `GET /assessments/{provider_assessment_id}/results`, including requests later rejected for invalid request data or unknown assessment IDs. Candidate-facing routes and coding submissions are not charged to the partner key. The limit applies to the token's lifetime total, not a monthly allowance. Requests at or over the limit return `429`; invalid, revoked, and expired keys return `401`. Raising the limit above the current usage reactivates an otherwise valid exhausted token.

The previously configured `PLAYLOGIX_API_KEY` is imported once at startup as **Legacy PlayLogix API key** to preserve the existing integration. It starts with a 100,000-request lifetime limit and expires one year after import. Its plaintext is not exposed in the admin page; existing holders can keep using it until expiry or revocation. New partners should receive their own managed key.

All request and response bodies are JSON. Errors use FastAPI's JSON shape, for example `{"detail":"Assessment not found."}`.

## 1. Create an assessment

```http
POST /assessments
```

Request:

```json
{
  "candidate_id": "app-8f3c1b2a",
  "candidate_name": "Ada Lovelace",
  "candidate_email": "ada@example.com",
  "difficulty_level": "medium",
  "dsa_count": 2,
  "aptitude": true,
  "callback_url": "https://hiring.example/api/public/coding/playlogix/webhook"
}
```

| Field | Type | Required | Rules |
|---|---|---:|---|
| `candidate_id` | string | Yes | 1–200 characters; SwiftHyre ID echoed in results |
| `candidate_name` | string | Yes | 1–200 characters |
| `candidate_email` | string | Yes | Verified PlayLogix account email used to bind this invitation |
| `difficulty_level` | string | Yes | `medium` or `hard` (lowercase) |
| `dsa_count` | integer | No | 1–10; defaults to `2` |
| `aptitude` | boolean | Yes | Adds the five-question aptitude section when `true` |
| `callback_url` | string | No | Public HTTPS URL; requires webhook configuration |

PlayLogix randomly selects the requested number of published problems at that difficulty. If there are not enough, the request fails with `422`.

Response (`200`):

```json
{
  "provider_assessment_id": "plx-<opaque-id>",
  "assessment_link": "https://play-logix.vercel.app/assessment/plx-<opaque-id>"
}
```

The assessment ID is an unguessable bearer token. The link remains usable until the candidate finishes the assessment. Candidate links should be treated as confidential. Repeating `POST /assessments` creates another assessment; there is no idempotency-key support. Do not blindly retry a timed-out create request, since the first request may have succeeded.

`candidate_id` is echoed in results, but the API has no `job_id` or `round` fields and does not deduplicate by candidate. Store each `provider_assessment_id` alongside SwiftHyre's job and round identifiers.

Example:

```bash
curl --fail-with-body \
  -X POST "$PLAYLOGIX_BASE_URL/assessments" \
  -H "Authorization: Bearer $PARTNER_API_KEY" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json' \
  -d '{
    "candidate_id":"app-8f3c1b2a",
    "candidate_name":"Ada Lovelace",
    "candidate_email":"ada@example.com",
    "difficulty_level":"medium",
    "dsa_count":2,
    "aptitude":true
  }'
```

Set `PLAYLOGIX_BASE_URL` to the production base URL above. Keep the API key in a server-side secret store.

## Candidate assessment workflow

SwiftHyre sends the returned `assessment_link` to the candidate. The candidate registers or signs in with the invited, email-verified address, confirms the assessment guidelines, and starts in full-screen mode. PlayLogix checks the account email against the required `candidate_email` and binds that account to the attempt.

The assessment runs in its own full-screen page with no dashboard or workspace navigation. It presents one assigned coding question at a time, with a server-enforced **30-minute limit per question**. If aptitude is included, the five questions share **one 5-minute total limit**. Expired questions are skipped; expired aptitude is scored zero. The attempt completes automatically after the last section.

Copy, cut, paste, and the context menu are blocked in the browser page. Refreshing, switching tabs, or leaving full-screen is recorded and warns the candidate. The fifth detected violation cancels the attempt and the candidate is told to contact the assessment administrator. Browsers cannot reliably prevent operating-system app switching, external devices, or modified clients; these controls detect common interruptions but do not provide high-stakes remote proctoring.

The candidate-side endpoints require the candidate's PlayLogix Bearer token:

| Method and path | Purpose |
|---|---|
| `GET /assessment-links/{assessment_id}/session` | Claim/restore the signed-in candidate session and retrieve only the current question |
| `POST /assessment-links/{assessment_id}/start` | Accept guidelines and start the server-side timer |
| `POST /assessment-links/{assessment_id}/integrity-violations` | Record a refresh, tab change, or full-screen exit |
| `POST /assessment-links/{assessment_id}/advance` | Move to the next coding question or section |
| `POST /assessment-links/{assessment_id}/aptitude` | Submit all five aptitude answers before the shared deadline |
| `POST /api/evaluate` | Run or submit code for the current question only |

The aptitude request contains five integer answer indexes, each from `0` to `3`, in displayed question order:

```json
{"answers":[2,2,0,1,2]}
```

Coding evaluation uses the existing PlayLogix judge. Run results are not scored; Submit records the best score for that problem. Candidate responses contain only an aggregate percentage, not hidden test inputs or expected outputs. A candidate cannot evaluate another assigned question early, use normal problem browsing while the attempt is pending/active, or use the standard workspace to submit code.

Unattempted or skipped questions score zero. `dsa_score` is the average of the best recorded per-question scores. If aptitude is enabled, overall `score` is the rounded average of `dsa_score` and `aptitude_score`; otherwise it equals `dsa_score`. Scores are integers from 0 to 100.

## 2. Pull results

```http
GET /assessments/{provider_assessment_id}/results
```

Use the same API-key headers as assessment creation.

Pending / active response (`200`):

```json
{
  "assessment_id": "plx-<opaque-id>",
  "candidate_id": "app-8f3c1b2a",
  "status": "in_progress",
  "integrity_violation_count": 1
}
```

Statuses are `pending`, `in_progress`, `completed`, or `cancelled`. `cancelled` includes `integrity_violation_count` and has no score. Completed response (`200`):

```json
{
  "assessment_id": "plx-<opaque-id>",
  "provider_assessment_id": "plx-<opaque-id>",
  "candidate_id": "app-8f3c1b2a",
  "candidate_email": "ada@example.com",
  "status": "completed",
  "score": 90,
  "dsa_score": 100,
  "aptitude_score": 80,
  "summary": "Completed the coding assessment (2/2 problems fully solved). Aptitude section completed.",
  "integrity_violation_count": 1,
  "details": {
    "12": {"problem_title": "Two Sum", "score": 100},
    "31": {"problem_title": "Merge Intervals", "score": 100},
    "dsa_score": 100,
    "aptitude_score": 80,
    "summary": "Completed the coding assessment (2/2 problems fully solved). Aptitude section completed."
  }
}
```

`aptitude_score` is omitted when aptitude was not requested. `assessment_id` and `provider_assessment_id` contain the same PlayLogix ID. `details` includes one entry per assigned problem, keyed by PlayLogix problem ID.

Example:

```bash
curl --fail-with-body \
  "$PLAYLOGIX_BASE_URL/assessments/$PROVIDER_ASSESSMENT_ID/results" \
  -H "Authorization: Bearer $PARTNER_API_KEY" \
  -H 'Accept: application/json'
```

## 3. Optional result webhook

Include `callback_url` when creating the assessment. On candidate completion, PlayLogix sends the same completed JSON result payload as the pull endpoint:

```http
POST <callback_url>
Content-Type: application/json
X-Playlogix-Secret: <PLAYLOGIX_WEBHOOK_SECRET>
```

The callback URL must use HTTPS and resolve to public IP addresses. `PLAYLOGIX_WEBHOOK_SECRET` is shared out of band; this is a static secret header, not an HMAC signature. Compare it securely and do not log it.

PlayLogix retries connection failures, `429`, and `5xx` responses up to three attempts with short backoff; redirects are not followed and other `4xx` responses are not retried. Delivery runs after the completion response and has no durable retry queue, so SwiftHyre should also support pull sync. Deduplicate webhook deliveries using `provider_assessment_id` because a retry can repeat a result.

## Errors and client behavior

| HTTP | Meaning | SwiftHyre action |
|---:|---|---|
| `200` | Assessment created, status read, or candidate action accepted | Use returned body |
| `401` | Missing or invalid API key / candidate token | Check the correct credential for that endpoint |
| `403` | Candidate email does not match the invite, or an isolated assessment blocks this route | Sign in with the invited account and use the assessment link |
| `429` | Partner API key has reached its request limit | Ask the PlayLogix administrator to review usage or raise the limit |
| `404` | Unknown assessment ID | Check the stored provider ID |
| `409` | Assessment already completed, aptitude already submitted, or candidate account conflict | Do not retry unchanged request |
| `422` | Invalid input, invalid callback URL, or insufficient published problems | Correct request/configuration |
| `503` | Webhook delivery is not configured | Contact the PlayLogix operator |
| `5xx` | Transient service error | Retry reads; only retry create if you can tolerate a duplicate assessment |

No separate staging environment or latency SLA is currently provisioned. Partner API request limits are set per key by an administrator. The existing candidate judge limits `/api/evaluate` to 30 requests per user per 60 seconds. Use reasonable HTTP timeouts and backoff for reads; create requests are not idempotent.
