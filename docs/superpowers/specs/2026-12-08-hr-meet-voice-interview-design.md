# HR Round Google Meet Voice Interview Design

**Date:** 2026-12-08  
**Status:** Draft (pending builder check & user approval)  
**Scope:** Candidate HR live voice interview UI replacement (`CandidateVoiceInterviewPage`), Gemini Live CV/project context & natural conversation orchestration (`hr_rounds`), and recruiter transcript display (`HRRoundPanel`).

---

## 1. Intent & Why

Currently, SwiftHyre's HR round (`/hr-interviews/:token`) behaves like a rigid form disguised as a voice call:
- `CandidateVoiceInterviewPage.tsx` lists all prepared questions before the call, displays a single question card below two small audio tiles, and requires the candidate to click a manual **"Next question"** button after a 1.9-second pause.
- `create_candidate_hr_session` in `backend/src/swifthire/hr_rounds/routes.py` sends **only** `job.description` to Gemini Live and instructs the model to ask one verbatim question at a time with **no follow-ups**. It never passes the candidate's extracted CV, work experience, or projects.
- `complete_candidate_hr_round` requires a rigid 1:1 `transcript` matching the exact count of prepared questions.

The goal is to replace this with a genuine **Google Meet–style two-sided live call** powered by **Google Live–style natural voice interaction**:
- One side is the **AI HR Interviewer**, the other side is the **Applicant**.
- The AI HR conducts a **natural-language conversation** grounded in the candidate's **extracted CV, experience, and projects**, blended with **casual HR questions** (motivation, team collaboration, work style, role interest).
- **Interruption & 5-second wait:** When the applicant starts speaking, the AI HR immediately stops talking (barge-in) and listens. When the applicant pauses/finishes speaking, the system waits **5 seconds** of silence before the AI HR responds or proceeds, so candidates aren't cut off mid-thought.
- Candidates have full interactive control like Google Meet + Google Live voice chat: mute/unmute mic, toggle live captions, open an interactive transcript/chat drawer (allowing typed messages/clarifications alongside voice), and end/submit the call.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. Replace the candidate HR interview screen with a responsive, Google Meet–style two-sided call interface (pre-call lobby + active full-stage call + completion screen).
2. Inject the candidate's extracted CV text (`resume_extracted_text`, falling back to `ResumeExtractor`), applicant name, and job description into the Gemini Live session setup (`systemInstruction`) server-side so the AI HR asks informed questions about the candidate's actual projects and experience alongside casual HR questions.
3. Enable natural, continuous, multi-turn conversation (no manual "Next question" button) with automatic follow-ups and smooth topic transitions.
4. Implement responsive **barge-in interruption** (stop AI audio immediately when the applicant speaks) and a **5-second silence wait** (`silenceDurationMs: 5000` + client pause state feedback) before the AI proceeds.
5. Support full user interaction in the Meet UI: mic mute/unmute, live captions (`CC`), interactive side chat/transcript drawer (for reading transcript or sending text messages into the live session), and Hang Up / Submit.
6. Accept and persist multi-turn conversation transcripts on `/api/hr-interviews/<token>/complete`, evaluate them with `hr_round_evaluation`, and display the conversation cleanly in the recruiter's `HRRoundPanel.tsx`.

### Non-Goals
- Enabling webcam video or performing any facial, gaze, or emotion analysis (the Meet call is voice-only with animated speaker tiles).
- Replacing `CloudModelProvider` (Groq/OpenAI-compatible) for `hr_round_questions` or `hr_round_evaluation`.
- Changing recruiter-gated hiring decisions (recruiter approval remains mandatory before advancing or rejecting).
- Adding multi-party WebRTC between a live human recruiter and the candidate.

### Anti-Goals
- Auto-advancing or auto-rejecting candidates based on the AI HR evaluation.
- Storing raw audio recordings on the server (only transcripts and evaluation summaries are persisted).
- Exposing `GEMINI_API_KEY` or raw system prompts in client bundles or public endpoints.
- Breaking existing manual HR evaluation (`evaluate_hr_round`) or existing `ReportingService` dashboard contracts.

---

## 3. Constraints

- **Credentials & Privacy:** Keep `GEMINI_API_KEY` server-side; browser connects using short-lived single-use ephemeral auth tokens from `POST /api/hr-interviews/<token>/session`.
- **Fairness & Disclosures:** Explicit candidate consent before starting audio capture; disclose clearly that no facial/emotion analysis is used and no raw audio is stored; prohibit questions about protected traits.
- **Audio Hardware & Browser Compatibility:** Use Web Audio API (`AudioContext` at 16 kHz capture / 24 kHz playback) with echo cancellation and noise suppression; voice-only call requires only microphone permission (no camera permission requested).
- **Accessibility:** Candidates must be able to read live captions and send typed responses/clarifications in the Meet chat drawer if their microphone drops or they need text input.

---

## 4. Approaches Considered

1. **Option 1: Direct CV Injection into Gemini Live + Google Meet Call UI (Selected)**
   - Load `_resume_text(application)` (plus `applicant_name`, `job.title`, `job.description`, and any prepared `questions` as loose topic anchors) directly into Gemini Live's `systemInstruction` in `create_candidate_hr_session`.
   - Replace `CandidateVoiceInterviewPage.tsx` with a Google Meet–style two-sided call interface with immediate barge-in, 5-second silence wait, live captions, and interactive chat/transcript drawer.
   - Update `/complete` to support full multi-turn conversation transcripts while remaining backward-compatible with fixed `transcript` submissions.
   - **Trade-off:** Lowest latency and simplest backend architecture; relies on Gemini Live interpreting the extracted CV text directly during the live session.

2. **Option 2: Pre-Parsed CV Project/Experience Dossier + Gemini Live Meet Call**
   - Add an extra LLM extraction step in `prepare_questions` to parse the CV into a structured JSON dossier (`projects`, `experience`, `skills`) before creating the Gemini Live session.
   - **Trade-off:** Extra LLM call and schema maintenance during setup; unnecessary when `resume_extracted_text` can be injected directly with clear prompting.

---

## 5. Architecture & Detailed Design

### 5.1 Backend: Session Context, Natural HR Prompt & Completion (`backend/src/swifthire/hr_rounds/`)

1. **CV & Project Context Loading (`routes.py`)**
   - In `create_candidate_hr_session(token)`:
     - Resolve CV text via `_resume_text(application)`. If `application.resume_extracted_text` was empty and `ResumeExtractor` succeeds, persist `application.resume_extracted_text` back to the application record so it is cached.
     - If `_resume_text(application)` raises `ExtractionError` (e.g., unreadable/missing file), do not fail the call setup with 500; pass a fallback note (`"Extracted CV text unavailable; ask the candidate to briefly walk through their relevant background and projects."`) so the interview can still proceed.
     - Include `application.applicant_name`, `job.title`, `job.company_name`, `job.description[:8000]`, extracted CV text (up to `16000` chars), and prepared role topics (`round_data.get('questions')`, framed as optional reference topics rather than a rigid script) in `systemInstruction`.

2. **Natural-Language Conversational System Prompt (`routes.py`)**
   - Replace the rigid verbatim-question prompt with a natural Google Live–style HR interviewer persona:
     - Warmly greet `{applicant_name}` by name, introduce yourself as the SwiftHyre AI HR interviewer for `{job.title}` (at `{company_name}` if set), and start with an easy icebreaker/opening.
     - Cover a natural mix of:
       1. **CV, Experience & Projects:** Reference specific roles, technologies, and projects found in `CANDIDATE CV` and ask about what they built, challenges, and decisions.
       2. **Role & Collaboration Fit:** Natural follow-ups on teamwork, ownership, and problem-solving relevant to `JOB DESCRIPTION`.
       3. **Casual HR Questions:** Motivation for the role, preferred work environment, what they enjoy working on, and goals.
     - **Turn-taking rules:** Ask **one** natural question or follow-up at a time. Keep your own spoken turns concise (1–3 sentences) so the conversation feels brisk and human.
     - **Interruption & Patience:** If the candidate interrupts while you are speaking, stop immediately, acknowledge briefly if appropriate, and listen. Do not rush; wait patiently if they pause to think.
     - **Closing:** After covering 5–7 meaningful exchanges (projects, experience, and casual HR topics) or when the candidate asks to finish, thank them warmly, summarize that the team will review the conversation, and invite them to click **End call** to submit.
     - **Guardrails:** Never ask about protected traits or unrelated personal matters; never score, promise outcomes, or make hiring decisions.

3. **Starter Topic Generation (`cloud_provider.py`, `service.py`)**
   - Update `hr_round_questions` prompt in `CloudModelProvider` so generated starter topics explicitly cover: CV projects/experience, collaboration/ownership, and casual HR motivation/fit (3–5 topics). Existing `HRRoundPanel.tsx` and pipeline tests keep working without breaking schema.

4. **Candidate Metadata Endpoint (`GET /api/hr-interviews/<token>`)**
   - Return `{ status, job_title, company_name, candidate_name, questions }` (keeping `questions` for API compatibility/pre-session metadata, while the candidate UI presents a clean Meet lobby rather than a static quiz list).

5. **Flexible Conversation Completion & Evaluation (`POST /api/hr-interviews/<token>/complete`)**
   - Accept `{ conversation: Array<{ speaker: 'hr' | 'candidate', text: string, timestamp?: string }> }` **or** legacy `{ transcript: Array<{ question: string, answer: string }> }`.
   - Validation for `conversation`:
     - Must be a non-empty list (max 200 turns).
     - Each turn must have `speaker in {'hr', 'candidate'}` and non-empty `text` (trimmed, capped at 12,000 chars).
     - Must contain at least one `candidate` turn with non-empty text (returns 400 if the candidate never responded).
   - Normalize `conversation` into structured `history` passed to `CloudModelProvider.complete(..., task='hr_round_evaluation', history=...)`:
     - Pair each candidate response (or grouped exchange) with the preceding HR question/prompt when storing `current['answers']` (`[{ question, competency, candidate_answer, recruiter_notes }]`) so `ReportingService` and `HRRoundPanel` remain compatible, **and** store the full chronological dialogue in `current['conversation']`.
   - Keep `application.status = 'hr_round_completed'`, `current['status'] = 'completed'`, `current['invitation']['status'] = 'completed'`, and `review_notice`.

---

### 5.2 Frontend: Google Meet–Style Live Call UI (`frontend/src/features/interviews/CandidateVoiceInterviewPage.tsx`)

1. **Call Lifecycle States:** `loading` → `lobby` → `connecting` → `live` → `submitting` → `completed` (plus `error` banner/recovery).

2. **Pre-Call Lobby (Google Meet "Ready to join?" Green Room)**
   - Two-column layout:
     - **Left:** Voice-only preview tile showing the applicant's initials avatar, a floating **Mic** check/mute toggle, and a live mic audio-level meter so the candidate can verify their microphone before joining (no camera requested).
     - **Right:** Role title (`{job_title}`), company name, brief overview (*"Natural conversation about your CV, projects, experience, and HR fit"*), explicit AI/audio consent checkbox (explicitly noting voice-only, no facial/emotion analysis, and no raw audio storage), and **"Join interview"** primary button.
   - Does **not** display the old rigid numbered question list.

3. **Active Google Meet Call Screen**
   - Uses a dedicated dark Meet viewport stage (`meet-call-shell`) with clean, distraction-free spacing:
   - **Top Bar:** Live dot + `"HR Interview · {job_title}"`, call duration timer (`MM:SS`), live state pill (`AI HR speaking` | `Listening…` | `Waiting 5s…` | `Muted` | `Connecting…`).
   - **Two-Sided Equal Participant Grid (`meet-stage-grid`):**
     - **AI HR Tile (Left):**
       - Displays an animated Google Live–inspired glowing voice orb/ring around the AI HR avatar (`SH` / SwiftHyre AI HR) that scales/pulses smoothly when AI audio is playing (`aiSpeaking === true`), plus an active speaker outline.
       - Bottom-left badge: `SwiftHyre AI HR` + status tag (`Speaking` / `Listening` / `Interrupted`).
     - **Applicant Tile (Right):**
       - Voice-only Meet participant tile showing the candidate avatar (`{initials}`) with an active green speaker ring and live audio-level pulse when candidate speech is detected (no webcam).
       - Bottom-left badge: `{candidate_name || 'You'}` + mute indicator (`Mic off` when muted) and `Voice only` tag.
   - **Live Captions Strip (toggleable, on by default):**
     - Shows the latest AI HR or Candidate speech transcription in real time (`outputTranscription` / `interimInputTranscription` / `inputTranscription`), plus a visual `"Listening — waiting 5s before responding…"` indicator during the 5-second pause window after the candidate stops speaking.
   - **Collapsible Side Drawer (`meet-chat-drawer`, Google Meet In-Call Messages / Transcript):**
     - Toggleable from the bottom bar.
     - Displays the full scrolling conversation history (`AI HR` and `You` message bubbles).
     - Includes a text input + Send button (`Send message`) so the candidate can type answers or clarifications anytime during the call (sent to Gemini Live via `connection.sendClientContent` or `connection.sendRealtimeInput({ text })` and recorded as a `candidate` turn in the conversation log).
   - **Bottom Meet Control Bar (`meet-controls-bar`):**
     - **Mic Toggle** (Mute / Unmute): Toggles PCM audio transmission and sends `connection.sendRealtimeInput({ audioStreamEnd: true })` on mute so VAD cleanly closes the audio segment.
     - **Captions (`CC`) Toggle**: Shows/hides the live caption strip.
     - **Chat / Transcript Toggle**: Opens/closes the right-hand conversation drawer (with unread badge if closed).
     - **End Call (`Hang up`) Button**: Red pill button that cleanly closes the live session, stops media tracks, and submits the `conversation` transcript to `/api/hr-interviews/<token>/complete`. (If the candidate hasn't spoken or sent any message yet, prompts or shows a clear inline notice rather than discarding the session.)

4. **Google Live Interruption (Barge-In) & 5-Second Wait Logic**
   - **Gemini Live Config:**
     - `responseModalities: [Modality.AUDIO]`
     - `inputAudioTranscription: {}`, `outputAudioTranscription: {}`, `sessionResumption: {}`
     - `realtimeInputConfig`:
       - `activityHandling: ActivityHandling.START_OF_ACTIVITY_INTERRUPTS`
       - `automaticActivityDetection`: `{ disabled: false, startOfSpeechSensitivity: StartSensitivity.START_SENSITIVITY_HIGH, endOfSpeechSensitivity: EndSensitivity.END_SENSITIVITY_LOW, prefixPaddingMs: 200, silenceDurationMs: 5000 }`
   - **Immediate Barge-In:**
     - When `serverContent.interrupted` is received, immediately call `clearPlayback(...)`, clear any queued AI playback state, and mark AI HR as `Listening`.
     - **Client-side fast barge-in:** While AI audio is actively playing (`playingSourcesRef.current.size > 0`) and mic is unmuted, compute short-window RMS energy of incoming mic frames (with `echoCancellation: true, noiseSuppression: true, autoGainControl: true`). If sustained speech energy exceeds threshold for ~180ms, immediately invoke `clearPlayback(...)` locally so the AI voice cuts off instantaneously as the candidate starts speaking, matching Google Live voice chat responsiveness.
   - **5-Second Wait Behavior:**
     - `silenceDurationMs: 5000` instructs Gemini Live to wait 5,000 ms of silence after the candidate stops speaking before committing end-of-speech and generating the next HR response.
     - On the UI, whenever candidate speech/interim transcription arrives, cancel any pause countdown and show `Listening…`; once speech pauses, start a visual 5-second pause timer (`waitingSeconds`) resetting on any new speech/interim transcript, and clearing when the AI begins responding.
   - **Conversation Transcript Accumulation:**
     - Accumulate AI HR output text from `outputTranscription.text` into the current HR turn (flushing on `turnComplete` or `interrupted`, preserving partial spoken text if interrupted).
     - Accumulate candidate speech from `inputTranscription.text` into the current candidate turn (using `interimInputTranscription.text` only for live captions preview), flushing when the AI starts a new turn, when the user sends a text message, or when the call ends.
   - **Initial Greeting Trigger:**
     - Right after `ai.live.connect` succeeds and audio capture starts, send one brief client trigger (`sendClientContent` with `"The candidate has joined the call. Greet them warmly and begin the HR interview."`) so the AI HR starts speaking naturally right away without waiting silently.

---

### 5.3 Recruiter Side (`frontend/src/features/interviews/HRRoundPanel.tsx`)

- In `HRRoundPanel.tsx`:
  - When `round.conversation` is present on a completed HR round, render a **"View interview conversation"** expandable section showing the chronological `AI HR` / `Candidate` dialogue turns alongside the existing `"View candidate answers"` fallback and model-generated evaluation summary.
  - Keep manual recruiter note evaluation (`evaluate_hr_round`) intact as a fallback for offline/manual interviews.

---

## 6. Decisions Confirmed & Calls Made

1. **Voice-Only Meet Tiles (Confirmed):** No webcam preview or camera permission is used; both the AI HR tile and Applicant tile display Meet-style participant avatars with animated speaking rings and live audio indicators.
2. **In-Call Chat/Transcript Drawer:** Included a Google Meet–style toggleable side drawer with live captions and a text input box so candidates can also type messages if needed, preserving accessibility.
3. **5-Second Wait Implementation:** Configured both Gemini Live's `silenceDurationMs: 5000` VAD setting and a synchronized client-side 5s pause indicator, plus immediate RMS + `interrupted` barge-in cutoff.
4. **Backward-Compatible `/complete` Schema:** Kept support for legacy `{ transcript: [...] }` alongside `{ conversation: [...] }` so existing tests and manual recruiter evaluations do not break.

---

## 7. What's Left to the Builder

- Exact CSS class names, dark/light theme variable integration, responsive mobile stacking of the two Meet tiles, and animation timing in `frontend/src/styles/app.css`.
- Exact RMS energy threshold and debounce frame count for client-side fast barge-in detection (e.g., ~0.035 RMS over 3 consecutive 4096-sample frames at 16 kHz, subject to browser testing).
- Comprehensive backend (`pytest`) and frontend (`vitest`) test coverage mocking `CloudModelProvider`, `urlopen` (`auth_tokens`), `MediaDevices`, `AudioContext`, and `@google/genai` `GoogleGenAI`.
