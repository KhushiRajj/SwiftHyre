# Playlogix Coding Assessment — API Integration Requirements

**Audience:** Playlogix API / Integration Developer  
**From:** SwiftHyre Engineering  
**Purpose:** Define the exact API endpoints, authentication details, request/response schemas (JSON or SOAP), and webhook specifications SwiftHyre needs from Playlogix to enable live coding assessment generation and automated score ingestion.

---

## 1. Integration Flow Overview

SwiftHyre orchestrates the candidate hiring pipeline and delegates coding + aptitude testing to Playlogix:

1. **Create Assessment (SwiftHyre → Playlogix):** When a recruiter invites a candidate to a coding round, SwiftHyre calls Playlogix with the candidate’s ID, name, difficulty level, DSA question count, and aptitude flag.
2. **Deliver Link (SwiftHyre → Candidate):** Playlogix returns a unique `assessment_link` and `assessment_id`. SwiftHyre emails that link directly to the candidate.
3. **Result Ingestion (Playlogix → SwiftHyre):** Once the candidate completes the assessment, SwiftHyre ingests the result in one of two ways (supporting both):
   - **Pull (Sync):** Recruiter clicks **Sync Playlogix Results** in SwiftHyre, which queries Playlogix’s results endpoint.
   - **Push (Webhook):** Playlogix `POST`s the completed result (JSON or SOAP XML) to SwiftHyre’s webhook endpoint.

---

## 2. Environment & Authentication Details Needed

Please provide the following for **Sandbox/Staging** and **Production**:

| Item | What We Need From Playlogix |
|---|---|
| **Base URL** | Root API URL (e.g., `https://api.playlogix.example/v1`) |
| **Authentication Method** | How SwiftHyre should authenticate (e.g., `Authorization: Bearer <API_KEY>`, `X-API-Key`, Basic Auth, or SOAP `<wsse:Security>` header) |
| **API Key / Credentials** | Sandbox test credentials and instructions for provisioning production keys |
| **Preferred Format** | Whether endpoints use **REST JSON**, **SOAP XML** (please include WSDL/XSD and `SOAPAction` headers), or both |
| **Rate Limits & Timeouts** | Request rate limits and expected response latency for assessment creation |

---

## 3. Endpoint 1: Create Candidate Assessment

### Inputs SwiftHyre Will Send
SwiftHyre sends the following parameters per candidate (and per coding round, if a job has Round 1 and Round 2):

| Field | Type | Required | Example | Description |
|---|---|---|---|---|
| `candidate_id` | `string` | Yes | `"app-8f3c1b2a"` | SwiftHyre’s unique application/candidate identifier |
| `candidate_name` | `string` | Yes | `"Ada Lovelace"` | Candidate full name |
| `difficulty_level` | `string` | Yes | `"medium"` | One of `"easy"`, `"medium"`, `"hard"` |
| `dsa_count` | `integer` | Yes | `2` | Number of DSA coding problems (`1`–`10`, default `2`) |
| `aptitude` | `boolean` | Yes | `true` | Whether to include an aptitude section (`true` / `false`) |

### Outputs SwiftHyre Expects Back
| Field | Type | Required | Description |
|---|---|---|---|
| `provider_assessment_id` (or `assessment_id` / `id`) | `string` | Yes | Playlogix’s unique ID for this assessment session (used later to fetch or correlate results) |
| `assessment_link` (or `url` / `test_url`) | `string` (`https://...`) | Yes | Unique candidate-facing test URL |

### Example JSON Request & Response (Current SwiftHyre Adapter Default)
```http
POST {PLAYLOGIX_BASE_URL}/assessments
Authorization: Bearer {PLAYLOGIX_API_KEY}
Content-Type: application/json
Accept: application/json

{
  "candidate_id": "app-8f3c1b2a",
  "candidate_name": "Ada Lovelace",
  "difficulty_level": "medium",
  "dsa_count": 2,
  "aptitude": true,
  "format": "json"
}
```
```json
{
  "provider_assessment_id": "plx-9a8b7c6d",
  "assessment_link": "https://assess.playlogix.example/session/plx-9a8b7c6d"
}
```

### Questions for Playlogix on Endpoint 1
1. What is the exact endpoint path/URL and HTTP method (or SOAP operation name + namespace)?
2. Are our field names (`candidate_id`, `candidate_name`, `difficulty_level`, `dsa_count`, `aptitude`) mapped 1:1, or does Playlogix expect different key names / enum values (e.g., `EASY`/`MEDIUM`/`HARD` or aptitude question count)?
3. How long is `assessment_link` valid, and is it single-use?
4. Can we pass optional metadata (such as `job_id` or `round` / `callback_url`), or is `candidate_id` sufficient?

---

## 4. Endpoint 2: Fetch Assessment Results (Pull API)

When a recruiter clicks **Sync Playlogix Results**, SwiftHyre queries Playlogix using `provider_assessment_id`.

### Inputs SwiftHyre Will Send
- `provider_assessment_id` (currently `GET {PLAYLOGIX_BASE_URL}/assessments/{provider_assessment_id}/results`).

### Outputs SwiftHyre Expects Back (JSON or SOAP XML)
| Field | Type | Required | Description |
|---|---|---|---|
| `score` (or `total_score` / `percentage`) | `number` (`0`–`100`) | Yes (when completed) | Overall score normalized to `0–100` (decimals are rounded to nearest integer) |
| `assessment_id` / `provider_assessment_id` | `string` | Recommended | Playlogix assessment ID |
| `candidate_id` | `string` | Recommended | Echoed SwiftHyre `candidate_id` |
| `summary` (or `feedback` / `status`) | `string` | Optional | Short human-readable summary or completion status |
| Section scores (e.g., `dsa_score`, `aptitude_score`) | `number` / `object` | Optional | Preserved in SwiftHyre’s `details` object for recruiter review |

### Pending / In-Progress Behavior
Please clarify what Playlogix returns if the candidate has **not yet completed** the assessment:
- HTTP status code (e.g., `200` with `"status": "pending"` / `"in_progress"`, or `202` / `404`), so SwiftHyre can show *"Assessment still in progress"* instead of treating it as an API error.

### Supported Result Formats
SwiftHyre’s parser natively accepts **either**:

#### Option A: JSON (`Content-Type: application/json`)
```json
{
  "assessment_id": "plx-9a8b7c6d",
  "candidate_id": "app-8f3c1b2a",
  "score": 86,
  "dsa_score": 90,
  "aptitude_score": 80,
  "summary": "Solved 2/2 DSA problems; 80% on aptitude."
}
```

#### Option B: SOAP XML (`Content-Type: text/xml` or `application/soap+xml`)
```xml
<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
  <soap:Body>
    <AssessmentResult>
      <AssessmentId>plx-9a8b7c6d</AssessmentId>
      <CandidateId>app-8f3c1b2a</CandidateId>
      <Score>86</Score>
      <DsaScore>90</DsaScore>
      <AptitudeScore>80</AptitudeScore>
      <Summary>Solved 2/2 DSA problems; 80% on aptitude.</Summary>
    </AssessmentResult>
  </soap:Body>
</soap:Envelope>
```
> **Security Note:** SwiftHyre rejects XML payloads containing `<!DOCTYPE` or `<!ENTITY` declarations.

---

## 5. Webhook / Push Callback (Optional but Recommended)

If Playlogix supports pushing results upon completion, SwiftHyre exposes:

- **Endpoint:** `POST {SWIFTHYRE_BASE_URL}/api/public/coding/playlogix/webhook`
- **Authentication:** Send a shared secret in either:
  - `X-Playlogix-Secret: <PLAYLOGIX_WEBHOOK_SECRET>`, or
  - `Authorization: Bearer <PLAYLOGIX_WEBHOOK_SECRET>`
- **Body:** Same JSON or SOAP XML result payload shown in Section 4 (must include `assessment_id`/`provider_assessment_id` or `candidate_id`, plus `score`/`total_score`/`percentage`).
- **Expected SwiftHyre Responses:**
  - `200 OK`: Result accepted and recorded.
  - `400 Bad Request`: Malformed JSON/XML or invalid score.
  - `401 Unauthorized`: Missing or invalid webhook secret.
  - `404 Not Found`: Unknown assessment/candidate.
  - `409 Conflict`: Candidate has already moved past that coding round or is closed (`accepted`/`rejected`).

### Questions for Playlogix on Webhooks
1. Does Playlogix support webhooks on assessment completion?
2. Can Playlogix send a static shared secret header (`X-Playlogix-Secret` or `Authorization: Bearer`), or does it use HMAC body signatures (e.g., `X-Signature-256`)?
3. What is Playlogix’s retry policy if SwiftHyre returns a transient `5xx`?

---

## 6. Quick Checklist for Playlogix Developer

Please reply with:
- [ ] Sandbox & Production **Base URLs** and **API Key / Auth mechanism**
- [ ] **Create Assessment** endpoint path, method, exact request/response schema (or WSDL if SOAP)
- [ ] **Get Results** endpoint path, method, exact completed + pending response schemas
- [ ] Whether **score** is always `0–100` (or raw points + max points, e.g., `17/20`)
- [ ] **Webhook** availability, auth header/signature format, and sample completed payload
- [ ] A **sandbox test account** or sample `curl` / Postman collection
