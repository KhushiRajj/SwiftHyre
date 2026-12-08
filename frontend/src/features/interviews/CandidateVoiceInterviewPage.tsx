import { useEffect, useRef, useState } from 'react';
import { useHrMeetSession } from './useHrMeetSession';

function getInitials(name?: string): string {
  const words = (name || '').trim().split(/\s+/).filter(Boolean);
  if (words.length >= 2) return `${words[0][0]}${words[1][0]}`.toUpperCase();
  if (words.length === 1 && words[0].length >= 2) return words[0].slice(0, 2).toUpperCase();
  return 'YOU';
}

function formatTimer(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export default function CandidateVoiceInterviewPage({ token }: { token: string }) {
  const {
    phase,
    hrInfo,
    consent,
    setConsent,
    muted,
    toggleMute,
    captionsEnabled,
    setCaptionsEnabled,
    aiSpeaking,
    candidateSpeaking,
    interrupted,
    waitingSeconds,
    micLevel,
    elapsedSeconds,
    liveCaption,
    conversation,
    error,
    statusText,
    startCall,
    sendTextMessage,
    endAndSubmitCall,
  } = useHrMeetSession({ token });

  const [chatOpen, setChatOpen] = useState(false);
  const [draftMessage, setDraftMessage] = useState('');
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (typeof window.scrollTo === 'function') window.scrollTo(0, 0);
  }, []);

  useEffect(() => {
    if (chatOpen) chatEndRef.current?.scrollIntoView?.({ behavior: 'smooth' });
  }, [chatOpen, conversation.length]);

  const candidateLabel = (hrInfo?.candidate_name || '').trim() || 'You';
  const candidateInitials = getInitials(hrInfo?.candidate_name);

  if (phase === 'completed') {
    return (
      <section className="interview-card interview-complete">
        <span className="voice-complete-mark" aria-hidden="true">✓</span>
        <p className="section-eyebrow">Interview complete</p>
        <h1>Thank you for your time.</h1>
        <p>{statusText}</p>
      </section>
    );
  }

  if (phase === 'loading') {
    return (
      <section className="interview-card">
        <p role="status">Loading HR interview room…</p>
      </section>
    );
  }

  if (phase === 'lobby') {
    return (
      <section className="meet-lobby" aria-label="HR interview green room">
        <div className="meet-lobby-preview">
          <div className="meet-lobby-stage">
            <div className="meet-lobby-avatar" aria-hidden="true">{candidateInitials}</div>
            <span className="meet-lobby-tag">Voice-only call · No camera required</span>
          </div>
          <div className="meet-lobby-meta">
            <span>Ready with your microphone</span>
            <small>Natural conversation · Interrupt anytime · 5s pause window</small>
          </div>
        </div>

        <div className="meet-lobby-join">
          <p className="section-eyebrow">{hrInfo?.company_name || 'SwiftHyre'} · HR round</p>
          <h1>{hrInfo?.job_title || 'HR interview'}</h1>
          <p className="meet-lobby-desc">
            Join a live, natural-language voice call with SwiftHyre AI HR. The interviewer will chat about your CV,
            experience, and projects alongside casual HR questions.
          </p>

          {error ? <p role="alert" className="voice-error-banner">{error}</p> : null}

          <label className="consent-control">
            <input
              type="checkbox"
              checked={consent}
              onChange={(event) => setConsent(event.target.checked)}
            />
            <span>
              I agree to process my interview audio live with the configured voice provider and my transcript with the
              configured AI model for recruiter evaluation. No raw audio, video, or facial/emotion analysis is used.
            </span>
          </label>

          <p className="meet-lobby-note" role="status">{statusText}</p>

          <button
            type="button"
            className="button button-primary meet-join-btn"
            disabled={!consent || !hrInfo}
            onClick={() => void startCall()}
          >
            Join interview
          </button>
        </div>
      </section>
    );
  }

  const liveBadgeLabel = phase === 'connecting'
    ? 'Connecting…'
    : phase === 'submitting'
      ? 'Submitting…'
      : phase === 'submit_error'
        ? 'Call ended'
        : muted
          ? 'Mic muted'
          : waitingSeconds > 0
            ? `Waiting ${waitingSeconds}s…`
            : interrupted
              ? 'Interrupted — listening'
              : aiSpeaking
                ? 'AI HR speaking'
                : candidateSpeaking
                  ? 'Listening to you…'
                  : 'Listening…';

  const handleChatSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (phase !== 'live' || !draftMessage.trim()) return;
    sendTextMessage(draftMessage);
    setDraftMessage('');
  };

  return (
    <section className="meet-call-shell" aria-label="Live HR interview call">
      <header className="meet-topbar">
        <div className="meet-topbar-title">
          <span className="voice-live-indicator" aria-hidden="true" />
          <strong>HR Interview</strong>
          <span>·</span>
          <span>{hrInfo?.job_title || 'SwiftHyre'}</span>
        </div>
        <div className="meet-topbar-status">
          <span className="meet-timer" aria-label="Call duration">{formatTimer(elapsedSeconds)}</span>
          <span className={`meet-state-pill${waitingSeconds > 0 ? ' is-waiting' : aiSpeaking ? ' is-ai' : ''}`}>
            {liveBadgeLabel}
          </span>
        </div>
      </header>

      {error ? <p role="alert" className="voice-error-banner meet-error-banner">{error}</p> : null}

      <div className={`meet-workspace${chatOpen ? ' with-drawer' : ''}`}>
        <div className="meet-stage-column">
          <div className="meet-stage-grid">
            <article className={`meet-tile meet-tile-hr${aiSpeaking ? ' is-speaking' : ''}`}>
              <div className={`meet-ai-orb${aiSpeaking ? ' is-speaking' : ''}${interrupted ? ' is-interrupted' : ''}`}>
                <span className="meet-orb-ring meet-orb-ring-outer" aria-hidden="true" />
                <span className="meet-orb-ring meet-orb-ring-inner" aria-hidden="true" />
                <div className="meet-avatar-circle meet-avatar-hr" aria-hidden="true">SH</div>
              </div>
              <div className="meet-tile-footer">
                <span className="meet-nameplate">
                  {aiSpeaking ? (
                    <span className="voice-speaking-bars" aria-hidden="true"><i /><i /><i /><i /></span>
                  ) : null}
                  <strong>SwiftHyre AI HR</strong>
                </span>
                <span className="meet-role-pill">
                  {aiSpeaking ? 'Speaking' : interrupted ? 'Interrupted' : 'Listening'}
                </span>
              </div>
            </article>

            <article className={`meet-tile meet-tile-candidate${candidateSpeaking && !muted ? ' is-speaking' : ''}`}>
              <div
                className="meet-candidate-ring"
                style={{ transform: `scale(${1 + (muted ? 0 : micLevel * 0.22)})` }}
                aria-hidden="true"
              />
              <div className="meet-avatar-circle meet-avatar-candidate" aria-hidden="true">
                {candidateInitials}
              </div>
              <div className="meet-tile-footer">
                <span className="meet-nameplate">
                  <span aria-hidden="true">{muted ? '🔇' : '🎙'}</span>
                  <strong>{candidateLabel}</strong>
                </span>
                <span className={`meet-role-pill${muted ? ' is-muted' : ''}`}>
                  {muted ? 'Mic off' : 'Voice only'}
                </span>
              </div>
            </article>
          </div>

          {captionsEnabled ? (
            <div className="meet-captions-bar" aria-live="polite">
              <div className="meet-caption-copy">
                {liveCaption ? (
                  <>
                    <span className="meet-caption-speaker">
                      {liveCaption.speaker === 'hr' ? 'AI HR' : 'You'}
                    </span>
                    <p>{liveCaption.text}</p>
                  </>
                ) : (
                  <p className="meet-caption-placeholder">{statusText}</p>
                )}
              </div>
              {waitingSeconds > 0 ? (
                <span className="meet-wait-chip">
                  Waiting {waitingSeconds}s before proceeding…
                </span>
              ) : null}
            </div>
          ) : null}
        </div>

        {chatOpen ? (
          <aside className="meet-chat-drawer" aria-label="In-call transcript and chat">
            <div className="meet-drawer-head">
              <h2>In-call transcript &amp; chat</h2>
              <button
                type="button"
                className="meet-drawer-close"
                aria-label="Close transcript and chat"
                onClick={() => setChatOpen(false)}
              >
                ×
              </button>
            </div>
            <div className="meet-drawer-messages">
              {conversation.length === 0 ? (
                <p className="meet-drawer-empty">Your conversation with SwiftHyre AI HR will appear here.</p>
              ) : (
                conversation.map((turn, index) => (
                  <div key={`${turn.timestamp}-${index}`} className={`meet-chat-bubble is-${turn.speaker}`}>
                    <span>{turn.speaker === 'hr' ? 'SwiftHyre AI HR' : candidateLabel}</span>
                    <p>{turn.text}</p>
                  </div>
                ))
              )}
              <div ref={chatEndRef} />
            </div>
            <form className="meet-chat-form" onSubmit={handleChatSubmit}>
              <input
                type="text"
                aria-label="Send a message to the interviewer"
                placeholder="Type a message or clarification…"
                value={draftMessage}
                onChange={(event) => setDraftMessage(event.target.value)}
                disabled={phase !== 'live'}
              />
              <button type="submit" className="button button-primary button-small" disabled={phase !== 'live' || !draftMessage.trim()}>
                Send
              </button>
            </form>
          </aside>
        ) : null}
      </div>

      <footer className="meet-controls-bar">
        <button
          type="button"
          className={`meet-control-btn${muted ? ' is-active-danger' : ''}`}
          aria-label={muted ? 'Unmute microphone' : 'Mute microphone'}
          aria-pressed={muted}
          disabled={phase !== 'live'}
          onClick={toggleMute}
        >
          <span aria-hidden="true">{muted ? '🔇' : '🎙'}</span>
          <span>{muted ? 'Unmute' : 'Mute'}</span>
        </button>

        <button
          type="button"
          className={`meet-control-btn${captionsEnabled ? ' is-active' : ''}`}
          aria-label="Toggle live captions"
          aria-pressed={captionsEnabled}
          onClick={() => setCaptionsEnabled((current) => !current)}
        >
          <span aria-hidden="true">CC</span>
          <span>Captions</span>
        </button>

        <button
          type="button"
          className={`meet-control-btn${chatOpen ? ' is-active' : ''}`}
          aria-label="Toggle transcript and chat"
          aria-pressed={chatOpen}
          onClick={() => setChatOpen((current) => !current)}
        >
          <span aria-hidden="true">💬</span>
          <span>Chat ({conversation.length})</span>
        </button>

        {phase === 'submit_error' ? (
          <button
            type="button"
            className="meet-control-btn meet-end-btn"
            onClick={() => void endAndSubmitCall()}
          >
            Retry submission
          </button>
        ) : (
          <button
            type="button"
            className="meet-control-btn meet-end-btn"
            disabled={phase === 'submitting' || phase === 'connecting'}
            onClick={() => void endAndSubmitCall()}
          >
            {phase === 'submitting' ? 'Submitting…' : 'End call'}
          </button>
        )}
      </footer>
    </section>
  );
}
