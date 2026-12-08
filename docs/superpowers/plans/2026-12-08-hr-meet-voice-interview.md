# HR Round Google Meet Voice Interview Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the rigid HR round UI with a voice-only Google Meet–style two-sided call screen where the AI HR conducts a natural-language interview grounded in the candidate's extracted CV, experience, and projects, stops immediately on user interruption, and waits 5 seconds before proceeding.

**Architecture:** The backend (`hr_rounds/routes.py` and `ai/cloud_provider.py`) injects the candidate's extracted CV text, name, job description, and flexible starter topics into Gemini Live's `systemInstruction` via `POST /api/hr-interviews/<token>/session`, and updates `POST /api/hr-interviews/<token>/complete` to evaluate and store multi-turn `conversation` transcripts alongside legacy `transcript` compatibility. On the frontend, `useHrMeetSession.ts` encapsulates `@google/genai` Live audio capture/playback, RMS + server `interrupted` barge-in, 5-second `silenceDurationMs` VAD + pause countdown, mute/unmute, and text chat; `CandidateVoiceInterviewPage.tsx` renders the Google Meet lobby and active two-sided call screen; `HRRoundPanel.tsx` displays the full recruiter-reviewable conversation.

**Tech Stack:** Python 3.11, Flask, pytest, React 18, TypeScript, `@google/genai` 3.8.0, Web Audio API, Vitest, Testing Library.

**Spec:** [../specs/2026-12-08-hr-meet-voice-interview-design.md](../specs/2026-12-08-hr-meet-voice-interview-design.md)

## Global Constraints

- Keep `GEMINI_API_KEY` strictly server-side; issue only short-lived ephemeral tokens from `POST /api/hr-interviews/<token>/session`.
- Voice-only Meet tiles: no webcam capture, no camera permissions, and no facial or emotion analysis.
- Store transcripts and job-related evaluation summaries only; never store raw audio recordings.
- Obtain explicit candidate consent before starting live audio capture; never auto-advance or auto-reject candidates.
- Preserve existing `evaluate_hr_round` manual recruiter notes flow and `ReportingService` dashboard contracts.

## Review Focus

- Candidate speaks while AI HR audio is playing — playback must stop immediately (`clearPlayback` on `serverContent.interrupted` and sustained local speech RMS) without dropping candidate speech (tested in Task 3 & Task 4).
- Candidate pauses mid-answer for less than 5 seconds — Gemini Live VAD uses `silenceDurationMs: 5000` and the client 5-second pause countdown resets if the candidate resumes speaking (tested in Task 3 & Task 4).
- Candidate clicks End Call before speaking or typing any response — frontend blocks submission with an inline prompt, and backend returns HTTP 400 when `conversation` has no `candidate` turn (tested in Task 2 & Task 4).
- Candidate `resume_extracted_text` is empty or PDF extraction fails at session creation — backend extracts/caches via `ResumeExtractor` or falls back gracefully without failing `POST /session` (tested in Task 1).
- Candidate mutes/unmutes microphone or sends a typed message in the Meet chat drawer — muting stops PCM frames and sends `audioStreamEnd: true`, and typed messages reach `sendClientContent` and enter the submitted transcript (tested in Task 3 & Task 4).

---

### Task 1: Backend CV & Project Context Injection and Natural HR Live Prompt

**Files:**
- Modify: `backend/src/swifthire/ai/cloud_provider.py:41-49`
- Modify: `backend/src/swifthire/hr_rounds/routes.py:47-53,197-256`
- Create: `backend/tests/hr_rounds/test_hr_round_voice.py`

**Interfaces:**
- Consumes: `Application.resume_extracted_text`, `Application.applicant_name`, `Job.title`, `Job.company_name`, `Job.description`, `ResumeExtractor.extract`
- Produces:
  - `GET /api/hr-interviews/<token>` returning `{"status": str, "job_title": str, "company_name": str, "candidate_name": str, "questions": list}` (or `{"status": "completed", "job_title": str, "company_name": str}`)
  - `POST /api/hr-interviews/<token>/session` sending Gemini Live `bidiGenerateContentSetup` with `systemInstruction` containing `CANDIDATE NAME`, `JOB DESCRIPTION`, `CANDIDATE CV`, `SUGGESTED TOPICS`, and natural conversational HR instructions.

- [ ] **Step 1: Write failing tests for CV/project injection, metadata, and error fallback**

Create `backend/tests/hr_rounds/test_hr_round_voice.py`:

```python
import json
from io import BytesIO
from urllib.parse import quote

from swifthire import create_app
from swifthire.applications.service import get_application_service
from swifthire.notifications.base import SendResult
from _auth_helpers import register_verified_user


class FakeEmailSender:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, text, idempotency_key):
        self.sent.append((to, subject, text, idempotency_key))
        return SendResult(status='sent', message_id=f'msg-{len(self.sent)}')


class FakeUrlResponse:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode('utf-8')

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _setup_hr_candidate(monkeypatch, *, resume_text: str | None = 'Built Realtime Ledger in Go and React; 4 years backend experience.', cv_bytes: bytes | None = None):
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'hr-voice-secret',
        'DATABASE_URL': '',
        'FRONTEND_BASE_URL': 'http://localhost:5173',
        'GEMINI_API_KEY': 'secret-gemini-key-123',
        'GEMINI_LIVE_MODEL': 'models/gemini-3.8-live',
        'SWIFTHYRE_MODEL_ENDPOINT': 'https://example.test/chat/completions',
        'SWIFTHYRE_MODEL_API_KEY': 'groq-key',
        'SWIFTHYRE_MODEL_NAME': 'test-model',
    })
    sender = FakeEmailSender()
    app.extensions['email_sender'] = sender

    recruiter = app.test_client()
    register_verified_user(recruiter, 'Hiring Manager', 'recruiter-hr@example.com', company_name='Acme Cloud')
    job = recruiter.post('/api/recruiter/jobs', json={
        'title': 'Full Stack Team Lead',
        'description': 'Lead full-stack web architecture, mentor engineers, and ship reliable APIs.',
        'status': 'published',
        'stage_order': ['hr_round'],
        'recommendation_threshold': 70,
    }).get_json()

    applicant = app.test_client()
    register_verified_user(applicant, 'Ada Lovelace', 'ada-hr@example.com', role='applicant')
    pdf_data = cv_bytes if cv_bytes is not None else b'%PDF-1.4\nBT\n(Built Realtime Ledger project in Go and React) Tj\nET\n%%EOF'
    application = applicant.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={'cv': (BytesIO(pdf_data), 'resume.pdf', 'application/pdf')},
        content_type='multipart/form-data',
    ).get_json()

    with app.app_context():
        svc = get_application_service()
        app_obj = svc.get_by_id(application['id'])
        app_obj.resume_extracted_text = resume_text
        svc.save()

    monkeypatch.setattr(
        'swifthire.ai.cloud_provider.CloudModelProvider.complete',
        lambda self, **kwargs: {
            'questions': [
                {'question': 'Walk me through your Realtime Ledger project.', 'competency': 'Project experience'},
                {'question': 'How do you handle mentoring and trade-offs as a lead?', 'competency': 'Leadership'},
                {'question': 'What kind of team culture brings out your best work?', 'competency': 'HR fit'},
            ]
        },
    )
    invited = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/hr-round/auto-invite")
    assert invited.status_code == 200
    token = sender.sent[-1][2].split('/hr-interviews/')[-1].splitlines()[0].strip()
    return app, recruiter, applicant, job, application, token


def test_candidate_hr_metadata_includes_candidate_and_company(monkeypatch):
    _, _, applicant, _, _, token = _setup_hr_candidate(monkeypatch)
    res = applicant.get(f'/api/hr-interviews/{quote(token, safe="")}')
    assert res.status_code == 200
    data = res.get_json()
    assert data['status'] == 'invited'
    assert data['job_title'] == 'Full Stack Team Lead'
    assert data['company_name'] == 'Acme Cloud'
    assert data['candidate_name'] == 'Ada Lovelace'


def test_create_session_requires_consent_and_injects_cv_and_projects(monkeypatch):
    _, _, applicant, _, _, token = _setup_hr_candidate(monkeypatch)

    no_consent = applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': False})
    assert no_consent.status_code == 400

    captured = {}

    def fake_urlopen(req, timeout=15):
        captured['body'] = json.loads(req.data.decode('utf-8'))
        captured['headers'] = dict(req.header_items())
        return FakeUrlResponse({'name': 'auth_tokens/ephemeral-abc'})

    monkeypatch.setattr('swifthire.hr_rounds.routes.urlopen', fake_urlopen)

    res = applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True})
    assert res.status_code == 200
    body = res.get_json()
    assert body['token'] == 'auth_tokens/ephemeral-abc'
    assert 'secret-gemini-key-123' not in json.dumps(body)

    instruction = captured['body']['bidiGenerateContentSetup']['systemInstruction']['parts'][0]['text']
    assert 'Ada Lovelace' in instruction
    assert 'Full Stack Team Lead' in instruction
    assert 'Realtime Ledger' in instruction
    assert '4 years backend experience' in instruction
    assert 'casual HR' in instruction.lower()
    assert 'never ask a follow-up' not in instruction.lower()


def test_create_session_gracefully_handles_unreadable_cv(monkeypatch):
    app, _, applicant, _, application, token = _setup_hr_candidate(
        monkeypatch,
        resume_text='Initial text for invite',
        cv_bytes=b'not-a-valid-pdf',
    )
    with app.app_context():
        svc = get_application_service()
        svc.get_by_id(application['id']).resume_extracted_text = None
        svc.save()

    captured = {}
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: captured.update({'body': json.loads(req.data.decode('utf-8'))}) or FakeUrlResponse({'name': 'auth_tokens/ephemeral-fallback'}),
    )

    res = applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True})
    assert res.status_code == 200
    instruction = captured['body']['bidiGenerateContentSetup']['systemInstruction']['parts'][0]['text']
    assert 'CV text unavailable' in instruction
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend\.venv\Scripts\python.exe -m pytest backend/tests/hr_rounds/test_hr_round_voice.py -v`
Expected: FAIL because `company_name` / `candidate_name` are missing from metadata and `CANDIDATE CV` / `Ada Lovelace` / `Realtime Ledger` are missing from `systemInstruction`.

- [ ] **Step 3: Update `hr_round_questions` prompt in `backend/src/swifthire/ai/cloud_provider.py:41-49`**

Update `elif task == 'hr_round_questions':` prompt so the 5 starter topics blend CV projects/experience, role collaboration/ownership, and casual HR questions (motivation, team culture, work style) while preserving the exact JSON contract `{"questions":[{"question":string,"competency":string}]}`.

- [ ] **Step 4: Update `_resume_text`, `get_candidate_hr_round`, and `create_candidate_hr_session` in `backend/src/swifthire/hr_rounds/routes.py`**

Implement:
1. `_resume_text(application)`: if `application.resume_extracted_text` is empty, extract via `ResumeExtractor().extract(cv)`, cache onto `application.resume_extracted_text`, and `get_application_service().save()`.
2. `get_candidate_hr_round(token)`: include `'company_name': getattr(job, 'company_name', '') or 'SwiftHyre'` and `'candidate_name': application.applicant_name` (and `'company_name'` on completed state).
3. `create_candidate_hr_session(token)`: resolve CV via `_resume_text(application)` wrapped in `try ... except ExtractionError` falling back to `'Extracted CV text unavailable; ask the candidate to summarize their relevant background and projects.'`; build natural conversational `systemInstruction` injecting `applicant_name`, `job.title`, `company_name`, `job.description[:8000]`, `cv_text[:16000]`, and `SUGGESTED TOPICS` from `round_data.get('questions')` with Google Live–style natural HR turn-taking, project/experience deep-dives, casual HR questions, immediate interruption handling, and no protected-trait/scoring violations.

- [ ] **Step 5: Run tests to verify Task 1 passes**

Run: `backend\.venv\Scripts\python.exe -m pytest backend/tests/hr_rounds/test_hr_round_voice.py -v`
Expected: PASS (3/3 tests).

- [ ] **Step 6: Commit Task 1**

```bash
git add backend/src/swifthire/ai/cloud_provider.py backend/src/swifthire/hr_rounds/routes.py backend/tests/hr_rounds/test_hr_round_voice.py
git commit -m "feat: inject candidate CV and natural HR prompt into live session"
```

---

### Task 2: Backend Multi-Turn Conversation Completion & Evaluation

**Files:**
- Modify: `backend/src/swifthire/hr_rounds/routes.py:258-291`
- Modify: `backend/tests/hr_rounds/test_hr_round_voice.py`

**Interfaces:**
- Consumes: `CloudModelProvider.complete(..., task='hr_round_evaluation', history=...)`, `_valid_result`, `_hr_invitation`
- Produces:
  - Helper `_normalize_hr_submission(payload: dict, questions: list[dict]) -> tuple[list[dict] | None, list[dict] | None, str | None]` returning `(clean_answers, conversation, error_message)`
  - `POST /api/hr-interviews/<token>/complete` supporting `{ conversation: [{ speaker: 'hr'|'candidate', text: str, timestamp?: str }] }` and legacy `{ transcript: [{ question: str, answer: str }] }`, storing `hr_round['conversation']` and `hr_round['answers']`.

- [ ] **Step 1: Write failing tests for conversation completion, validation, and legacy compatibility**

Append to `backend/tests/hr_rounds/test_hr_round_voice.py`:

```python
def test_complete_accepts_natural_conversation_and_persists_turns_and_answers(monkeypatch):
    app, _, applicant, _, application, token = _setup_hr_candidate(monkeypatch)
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: FakeUrlResponse({'name': 'auth_tokens/ephemeral-conv'}),
    )
    assert applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True}).status_code == 200

    eval_calls = []

    def fake_complete(self, *, job_description, resume_text, **kwargs):
        if kwargs.get('task') == 'hr_round_evaluation':
            eval_calls.append(kwargs.get('history'))
            return {
                'score': 89,
                'summary': 'Strong technical ownership and clear communication.',
                'recommendation': 'strong_fit',
                'criteria': [{'name': 'Project Ownership', 'score': 90, 'evidence': 'Led Realtime Ledger rollout.'}],
            }
        raise AssertionError(f"Unexpected task: {kwargs.get('task')}")

    monkeypatch.setattr('swifthire.ai.cloud_provider.CloudModelProvider.complete', fake_complete)

    conversation = [
        {'speaker': 'hr', 'text': 'Hi Ada, tell me about your Realtime Ledger project.'},
        {'speaker': 'candidate', 'text': 'I designed the event-sourcing pipeline in Go and React.'},
        {'speaker': 'hr', 'text': 'What makes a team environment great for you?'},
        {'speaker': 'candidate', 'text': 'Clear ownership, candid code reviews, and steady shipping.'},
    ]
    res = applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/complete', json={'conversation': conversation})
    assert res.status_code == 200
    assert res.get_json() == {'status': 'completed'}
    assert len(eval_calls) == 1
    assert len(eval_calls[0]) == 2

    with app.app_context():
        stored = get_application_service().get_by_id(application['id'])
        assert stored.status == 'hr_round_completed'
        assert stored.hr_round['status'] == 'completed'
        assert len(stored.hr_round['conversation']) == 4
        assert stored.hr_round['answers'][0]['candidate_answer'] == 'I designed the event-sourcing pipeline in Go and React.'
        assert stored.hr_round['result']['score'] == 89


def test_complete_rejects_conversation_without_candidate_turn(monkeypatch):
    _, _, applicant, _, _, token = _setup_hr_candidate(monkeypatch)
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: FakeUrlResponse({'name': 'auth_tokens/ephemeral-empty'}),
    )
    assert applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True}).status_code == 200

    res = applicant.post(
        f'/api/hr-interviews/{quote(token, safe="")}/complete',
        json={'conversation': [{'speaker': 'hr', 'text': 'Hello, can you hear me?'}]},
    )
    assert res.status_code == 400


def test_complete_preserves_legacy_transcript_compatibility(monkeypatch):
    app, _, applicant, _, application, token = _setup_hr_candidate(monkeypatch)
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: FakeUrlResponse({'name': 'auth_tokens/ephemeral-legacy'}),
    )
    assert applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True}).status_code == 200
    monkeypatch.setattr(
        'swifthire.ai.cloud_provider.CloudModelProvider.complete',
        lambda self, **kwargs: {
            'score': 80,
            'summary': 'Solid answers.',
            'recommendation': 'strong_fit',
            'criteria': [{'name': 'Communication', 'score': 80, 'evidence': 'Clear responses.'}],
        },
    )

    res = applicant.post(
        f'/api/hr-interviews/{quote(token, safe="")}/complete',
        json={'transcript': [{'answer': 'One'}, {'answer': 'Two'}, {'answer': 'Three'}]},
    )
    assert res.status_code == 200
    with app.app_context():
        stored = get_application_service().get_by_id(application['id'])
        assert len(stored.hr_round['answers']) == 3
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `backend\.venv\Scripts\python.exe -m pytest backend/tests/hr_rounds/test_hr_round_voice.py -v`
Expected: FAIL with 400 on `test_complete_accepts_natural_conversation_and_persists_turns_and_answers`.

- [ ] **Step 3: Implement `_normalize_hr_submission` and update `complete_candidate_hr_round` in `backend/src/swifthire/hr_rounds/routes.py`**

Implement `_normalize_hr_submission(payload, questions)`:
- If `isinstance(payload, dict) and 'conversation' in payload`:
  - Validate list non-empty, `<= 200` items, each item dict with `speaker in {'hr', 'candidate'}` and stripped non-empty `text` (`len <= 12000`).
  - Verify at least one `'candidate'` turn exists.
  - Pair each candidate turn (merging consecutive candidate turns if uninterrupted, or 1 entry per candidate turn paired with the latest HR prompt text or `'General HR conversation'`) into `clean_answers` with `'competency': 'HR conversation'` and `'recruiter_notes': ''`.
- Else fall back to validating `transcript` against `questions`.
- In `complete_candidate_hr_round`, pass `clean_answers` to `hr_round_evaluation` and store `'conversation': conversation` when present alongside `'answers': clean_answers`.

- [ ] **Step 4: Run tests to verify Task 2 passes**

Run: `backend\.venv\Scripts\python.exe -m pytest backend/tests/hr_rounds/test_hr_round_voice.py -v`
Expected: PASS (6/6 tests).

- [ ] **Step 5: Commit Task 2**

```bash
git add backend/src/swifthire/hr_rounds/routes.py backend/tests/hr_rounds/test_hr_round_voice.py
git commit -m "feat: support multi-turn conversation completion for HR voice interviews"
```

---

### Task 3: Frontend Voice Session Controller (`useHrMeetSession.ts`) with Barge-In & 5-Second Wait

**Files:**
- Create: `frontend/src/features/interviews/useHrMeetSession.ts`
- Create: `frontend/src/features/interviews/CandidateVoiceInterviewPage.test.tsx`

**Interfaces:**
- Produces:
  - `ConversationTurn = { speaker: 'hr' | 'candidate'; text: string; timestamp: string }`
  - `CallPhase = 'loading' | 'lobby' | 'connecting' | 'live' | 'submitting' | 'completed'`
  - `HrInterviewInfo = { status: string; job_title: string; company_name?: string; candidate_name?: string; questions?: Array<{ question: string; competency: string }> }`
  - `useHrMeetSession({ token: string })` returning `{ phase, hrInfo, consent, setConsent, muted, toggleMute, captionsEnabled, setCaptionsEnabled, aiSpeaking, candidateSpeaking, interrupted, waitingSeconds, micLevel, elapsedSeconds, liveCaption, conversation, error, statusText, startCall, sendTextMessage, endAndSubmitCall }`

- [ ] **Step 1: Write failing unit tests for barge-in, 5-second wait, mute, chat input, and submission guard**

Create `frontend/src/features/interviews/CandidateVoiceInterviewPage.test.tsx` mocking `window.fetch`, `navigator.mediaDevices.getUserMedia`, `AudioContext`, and `@google/genai` (`GoogleGenAI`) to test:
1. Renders Google Meet pre-call lobby (without listing rigid numbered questions and without requesting camera/`video` permissions).
2. Joins call after consent, configures `GoogleGenAI` `live.connect` with `silenceDurationMs: 5000` and `ActivityHandling.START_OF_ACTIVITY_INTERRUPTS`, and sends initial greeting prompt.
3. Immediate barge-in: when `serverContent.interrupted` arrives while AI audio is playing, playback stops immediately and status updates to listening.
4. 5-second wait countdown: when candidate speech pauses (`inputTranscription`), a 5-second wait indicator ticks down and resets if the candidate speaks again before 5 seconds elapse.
5. Mute toggle sends `audioStreamEnd: true`, chat drawer sends typed candidate text via `sendClientContent`, and End Call blocks empty candidate submissions or posts `{ conversation }` to `/api/hr-interviews/<token>/complete`.

- [ ] **Step 2: Run Vitest to verify tests fail**

Run: `npx vitest run src/features/interviews/CandidateVoiceInterviewPage.test.tsx` (in `frontend/`)
Expected: FAIL because `useHrMeetSession.ts` does not exist and `CandidateVoiceInterviewPage.tsx` still renders the old UI.

- [ ] **Step 3: Implement `frontend/src/features/interviews/useHrMeetSession.ts`**

Implement the custom hook encapsulating:
- Metadata fetch `GET /api/hr-interviews/${encodeURIComponent(token)}` on mount.
- Pre-call mic preview level monitoring (or clean mic test toggle on lobby) without requesting camera permissions (`{ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } }`).
- `startCall()`:
  - Requests ephemeral token via `POST /api/hr-interviews/${encodeURIComponent(token)}/session` (`{ consent: true }`).
  - Connects `ai.live.connect` with `responseModalities: [Modality.AUDIO]`, `inputAudioTranscription: {}`, `outputAudioTranscription: {}`, `sessionResumption: {}`, and `realtimeInputConfig: { activityHandling: ActivityHandling.START_OF_ACTIVITY_INTERRUPTS, automaticActivityDetection: { disabled: false, startOfSpeechSensitivity: StartSensitivity.START_SENSITIVITY_HIGH, endOfSpeechSensitivity: EndSensitivity.END_SENSITIVITY_LOW, prefixPaddingMs: 200, silenceDurationMs: 5000 } }`.
  - Streams 16 kHz Int16 PCM over `sendRealtimeInput` when `!mutedRef.current`.
  - Computes per-frame RMS energy: updates `micLevel`, sets `candidateSpeaking` when active, and if `playingSourcesRef.current.size > 0 && !mutedRef.current && rms >= 0.035` for 3 consecutive frames, clears playback immediately for zero-lag barge-in.
  - Handles `serverContent.interrupted` (clear playback, flush partial HR buffer, reset `aiSpeaking = false`, set `interrupted = true`).
  - Handles `interimInputTranscription` & `inputTranscription` (updates `liveCaption`, appends to buffered candidate text, starts/resets a 5-second `waitingSeconds` countdown timer once speech pauses).
  - Handles `outputTranscription` & `modelTurn.parts` audio playback (flushes any buffered candidate turn into `conversation`, plays 24 kHz PCM, clears `waitingSeconds`).
  - Handles `turnComplete` (flushes buffered HR turn into `conversation`).
  - Sends initial greeting trigger via `connection.sendClientContent`.
- `toggleMute()`: flips `mutedRef`, sends `connection.sendRealtimeInput({ audioStreamEnd: true })` when muting.
- `sendTextMessage(text)`: flushes buffers, clears playback if AI was speaking, appends `{ speaker: 'candidate', text, timestamp }` to `conversation`, sends via `connection.sendClientContent`.
- `endAndSubmitCall()`: flushes pending buffers; checks `turns.some((t) => t.speaker === 'candidate' && t.text.trim())` (if false, sets inline error `'Please share at least one response before submitting the interview.'` and returns without discarding the call); releases session/audio and posts `{ conversation: turns }` to `/api/hr-interviews/${encodeURIComponent(token)}/complete`.

- [ ] **Step 4: Proceed immediately to Task 4 UI so `CandidateVoiceInterviewPage.test.tsx` exercises the full hook + Meet UI together** (or verify hook exports compile with `tsc -b`).

Run: `npx tsc -b` (in `frontend/`)
Expected: PASS with 0 TypeScript errors in `useHrMeetSession.ts`.

---

### Task 4: Google Meet Two-Sided Call UI & Styles (`CandidateVoiceInterviewPage.tsx` & `app.css`)

**Files:**
- Modify: `frontend/src/features/interviews/CandidateVoiceInterviewPage.tsx`
- Modify: `frontend/src/styles/app.css:264-320,567-595,780-810`
- Test: `frontend/src/features/interviews/CandidateVoiceInterviewPage.test.tsx`

**Interfaces:**
- Consumes: `useHrMeetSession` from `./useHrMeetSession`
- Produces: Replaced `CandidateVoiceInterviewPage({ token }: { token: string })` rendering Lobby, Active Google Meet Call Stage (AI HR tile + Applicant voice-only tile + live captions + collapsible chat/transcript drawer + bottom Meet controls bar), and Completion screen.

- [ ] **Step 1: Replace `CandidateVoiceInterviewPage.tsx` using `useHrMeetSession`**

Implement clean, accessible Google Meet–style UI:
- **Completed view:** `interview-complete` card with checkmark, `"Thank you for your time."`, and status text.
- **Lobby view (`meet-lobby`):**
  - Left preview card: candidate initials avatar, `"Voice-only interview"`, and mic check note.
  - Right join card: `{hrInfo.company_name}`, `{hrInfo.job_title}`, concise description (*"Live natural-language conversation covering your CV, experience, projects, and HR questions."*), consent checkbox, and `"Join interview"` button.
- **Live Meet Call view (`meet-call-shell`):**
  - Top bar: live indicator dot, `{hrInfo.job_title}`, call timer (`MM:SS`), and status pill (`AI HR speaking` | `Listening…` | `Waiting {waitingSeconds}s…` | `Interrupted — listening` | `Mic muted` | `Connecting…`).
  - `meet-stage-grid` (two equal side-by-side participant tiles):
    - AI HR tile (`meet-tile meet-tile-hr`): animated Google Live–inspired orb/rings (`is-speaking` class when `aiSpeaking`), `"SH"` / AI HR emblem, bottom-left name tag `SwiftHyre AI HR` + status tag.
    - Applicant tile (`meet-tile meet-tile-candidate`): candidate initials avatar with active speaker ring (`is-speaking` when `candidateSpeaking && !muted`), bottom-left name tag `{hrInfo?.candidate_name || 'You'}` + `Mic off` / `Voice only` tag.
  - Live Captions strip (`meet-captions-bar`, shown when `captionsEnabled`): displays active `liveCaption` speaker & text plus 5-second pause countdown notice when `waitingSeconds > 0`.
  - Toggleable right-hand Chat / Transcript drawer (`meet-chat-drawer`): scrollable dialogue list (`AI HR` vs `You`) and form (`input[aria-label="Send a message to the interviewer"]` + `Send` button).
  - Bottom Meet controls bar (`meet-controls-bar`): `Mute` / `Unmute` button, `Captions` toggle (`aria-pressed`), `Chat` drawer toggle (`aria-pressed`), and red `End call` button.

- [ ] **Step 2: Add Google Meet layout & dark/light/mobile styles in `frontend/src/styles/app.css`**

Style `.meet-lobby`, `.meet-call-shell`, `.meet-topbar`, `.meet-stage-grid` (2 equal columns desktop, stacked mobile), `.meet-tile`, `.meet-ai-orb` animated speaking rings, `.meet-captions-bar`, `.meet-chat-drawer`, `.meet-controls-bar`, and `:root[data-theme="dark"]` overrides.

- [ ] **Step 3: Run frontend tests & typecheck**

Run: `npx vitest run src/features/interviews/CandidateVoiceInterviewPage.test.tsx` and `npx tsc -b` (in `frontend/`)
Expected: PASS (all test cases green, 0 TS errors).

- [ ] **Step 4: Commit Tasks 3 & 4**

```bash
git add frontend/src/features/interviews/useHrMeetSession.ts frontend/src/features/interviews/CandidateVoiceInterviewPage.tsx frontend/src/features/interviews/CandidateVoiceInterviewPage.test.tsx frontend/src/styles/app.css
git commit -m "feat: replace HR interview UI with Google Meet voice call screen"
```

---

### Task 5: Recruiter Conversation Display (`HRRoundPanel.tsx`) & Full Verification

**Files:**
- Modify: `frontend/src/features/interviews/HRRoundPanel.tsx`
- Modify: `frontend/src/styles/app.css`
- Modify: `frontend/src/features/interviews/CandidateVoiceInterviewPage.test.tsx`

**Interfaces:**
- Consumes: `application.hr_round.conversation` and `application.hr_round.answers` from `/api/recruiter/jobs/<job_id>/applications/<application_id>/hr-round`
- Produces: Recruiter view displaying chronological `AI HR` / `Candidate` conversation turns when present, while preserving `answers` and manual evaluation.

- [ ] **Step 1: Add failing test for `HRRoundPanel` displaying `conversation` turns**

Add a test in `frontend/src/features/interviews/CandidateVoiceInterviewPage.test.tsx` verifying that when `/hr-round` returns `status: 'completed'` with `conversation: [{ speaker: 'hr', text: '...' }, { speaker: 'candidate', text: '...' }]` and `result`, `HRRoundPanel` renders `"View interview conversation"` with speaker labels and candidate text.

- [ ] **Step 2: Run test to verify it fails**

Run: `npx vitest run src/features/interviews/CandidateVoiceInterviewPage.test.tsx` (in `frontend/`)
Expected: FAIL because `HRRoundPanel` does not render `round.conversation`.

- [ ] **Step 3: Update `HRRoundPanel.tsx` and `app.css`**

Add `conversation?: Array<{ speaker: 'hr' | 'candidate'; text: string; timestamp?: string }>` to `HrRound` in `HRRoundPanel.tsx` and render `<details className="result-summary hr-conversation-log"><summary>View interview conversation</summary>...</details>` when `round?.status === 'completed' && round.conversation?.length`.

- [ ] **Step 4: Run full relevant backend & frontend test suites and build**

Run:
- `backend\.venv\Scripts\python.exe -m pytest backend/tests/hr_rounds/test_hr_round_voice.py backend/tests/reporting/test_dashboard_api.py -v`
- `npx vitest run src/features/interviews/CandidateVoiceInterviewPage.test.tsx` (in `frontend/`)
- `npm run build` (in `frontend/`)
Expected: PASS across all tests and clean Vite production build.

- [ ] **Step 5: Commit Task 5**

```bash
git add frontend/src/features/interviews/HRRoundPanel.tsx frontend/src/styles/app.css frontend/src/features/interviews/CandidateVoiceInterviewPage.test.tsx
git commit -m "feat: show HR voice conversation transcript in recruiter panel"
```
