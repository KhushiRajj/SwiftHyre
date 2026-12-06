import { useEffect, useState } from 'react';
import { requestJson } from '../../api';

type InterviewState =
  | { status: 'pending'; question: string; question_number: number; total_questions: number }
  | { status: 'completed'; result: { score: number; summary: string; criteria?: Array<{ name: string; score: number; evidence: string }>; recommendation?: string } };

export default function CandidateInterviewPage({ token }: { token: string }) {
  const [interview, setInterview] = useState<InterviewState>();
  const [answer, setAnswer] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const load = () => requestJson<InterviewState>(`/api/interviews/${encodeURIComponent(token)}`)
    .then(setInterview).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not open this interview.'))
    .finally(() => setLoading(false));
  useEffect(() => { void load(); }, [token]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(''); setSubmitting(true);
    try {
      const next = await requestJson<InterviewState>(`/api/interviews/${encodeURIComponent(token)}/answer`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ answer }),
      });
      setInterview(next); setAnswer('');
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not submit your answer.'); }
    finally { setSubmitting(false); }
  };

  if (loading) return <section className="interview-card"><p role="status">Opening your AI interview…</p></section>;
  if (error && !interview) return <section className="interview-card"><p role="alert">{error}</p></section>;
  if (interview?.status === 'completed') return (
    <section className="interview-card interview-complete">
      <p className="section-eyebrow">Interview complete</p><h1>Thank you for your time.</h1>
      <p>Your responses have been submitted for recruiter review.</p>
    </section>
  );
  if (!interview || interview.status !== 'pending') return null;
  return (
    <section className="interview-card">
      <p className="section-eyebrow">AI interview · Question {interview.question_number} of {interview.total_questions}</p>
      <h1>Tell us about your work</h1>
      <p><a href={`/voice-interviews/${encodeURIComponent(token)}`}>Choose the live voice interview instead</a></p>
      <div className="interview-question"><span>Question {interview.question_number}</span><p>{interview.question}</p></div>
      <form onSubmit={(event) => { void submit(event); }}>
        <label htmlFor="interview-answer">Your answer</label>
        <textarea id="interview-answer" value={answer} onChange={(event) => setAnswer(event.target.value)} maxLength={12000} required placeholder="Use specific examples from your experience and projects." />
        {error ? <p role="alert">{error}</p> : null}
        <button className="button button-primary" type="submit" disabled={submitting || !answer.trim()}>{submitting ? 'Sending…' : 'Submit answer'}</button>
      </form>
    </section>
  );
}
