import { useEffect, useState } from 'react';
import { requestJson } from '../../api';

type HrRound = {
  status: 'not_started' | 'prepare_failed' | 'prepared' | 'invited' | 'invite_failed' | 'in_progress' | 'completed';
  error?: string;
  invitation?: { status?: string; expires_at?: string; error?: string | null };
  questions?: Array<{ question: string; competency: string }>;
  conversation?: Array<{ speaker: 'hr' | 'candidate'; text: string; timestamp?: string }>;
  answers?: Array<{ question: string; competency: string; candidate_answer: string; recruiter_notes: string }>;
  result?: { score: number; summary: string; recommendation: string; criteria: Array<{ name: string; score: number; evidence: string }> } | null;
  review_notice?: string;
};

export default function HRRoundPanel({ jobId, applicationId }: { jobId: string; applicationId: string }) {
  const [round, setRound] = useState<HrRound>();
  const [answers, setAnswers] = useState<Array<{ answer: string; recruiter_notes: string }>>([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const base = `/api/recruiter/jobs/${encodeURIComponent(jobId)}/applications/${encodeURIComponent(applicationId)}/hr-round`;

  const load = () => requestJson<HrRound>(base).then((data) => {
    setRound(data);
    setAnswers(data.questions?.map((_, index) => ({
      answer: data.answers?.[index]?.candidate_answer ?? '',
      recruiter_notes: data.answers?.[index]?.recruiter_notes ?? '',
    })) ?? []);
  }).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load HR round.')).finally(() => setLoading(false));
  useEffect(() => { void load(); }, [base]);

  const retryAutomaticInvite = async () => {
    setBusy(true); setError('');
    try {
      await requestJson(`${base}/auto-invite`, { method: 'POST' });
      await load();
    }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not prepare and email the HR interview.'); void load(); }
    finally { setBusy(false); }
  };
  const invite = async () => {
    setBusy(true); setError('');
    try {
      const result = await requestJson<{ status: string; error?: string }>(`${base}/invite`, { method: 'POST' });
      if (result.status !== 'sent') throw new Error(result.error || 'Could not send HR interview link.');
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not send HR interview link.'); void load(); }
    finally { setBusy(false); }
  };
  const evaluate = async (event: React.FormEvent) => {
    event.preventDefault(); setBusy(true); setError('');
    try { setRound(await requestJson<HrRound>(`${base}/evaluate`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ answers }) })); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not evaluate HR notes.'); }
    finally { setBusy(false); }
  };
  const canEvaluate = answers.length > 0 && answers.every((item) => item.answer.trim() || item.recruiter_notes.trim());
  const roundStatus = round?.status === 'completed' ? 'Interview complete'
    : round?.status === 'in_progress' ? 'Candidate in interview'
      : round?.status === 'invited' ? 'Invitation sent'
        : round?.status === 'invite_failed' ? 'Email needs attention'
          : round?.status === 'prepare_failed' ? 'Setup needs attention'
            : round?.status === 'prepared' ? 'Ready to invite' : 'HR round';

  return <section className="jobs-panel hr-round-panel">
    <div className="panel-heading hr-round-heading"><div><p className="section-eyebrow">Candidate HR round</p><h2>HR interview</h2><p>Candidates who pass coding round 2 are emailed a private live HR interview link automatically. Review their transcript and model-generated evidence here.</p></div><span className={`hr-round-status status-${round?.status ?? 'loading'}`}>{loading ? 'Loading...' : roundStatus}</span></div>
    {error ? <p role="alert">{error}</p> : null}
    {!loading && !round?.questions?.length ? <><p role={round?.error ? 'alert' : 'status'}>{round?.error || 'The interview link has not been set up yet.'}</p><button className="button button-primary" type="button" onClick={() => void retryAutomaticInvite()} disabled={busy}>{busy ? 'Preparing and sending...' : 'Set up and send HR invitation'}</button></> : null}
    {round?.questions?.length && round.status !== 'completed' ? <div className="hr-round-invitation">
      <button className="button button-primary" type="button" onClick={() => void invite()} disabled={busy}>{busy ? 'Sending…' : round.status === 'invite_failed' ? 'Retry HR voice interview email' : round.status === 'invited' || round.status === 'in_progress' ? 'Resend HR voice interview link' : 'Email HR voice interview link'}</button>
      {round.invitation?.status === 'sent' ? <p role="status">HR interview link sent. It expires {round.invitation.expires_at ? new Date(round.invitation.expires_at).toLocaleString() : 'in 7 days'}.</p> : null}
      {round.invitation?.error ? <p role="alert">{round.invitation.error}</p> : null}
    </div> : null}
    {round?.questions?.length && round.status !== 'completed' ? <details className="hr-manual-review"><summary>Enter notes from a manual HR interview</summary><form onSubmit={(event) => { void evaluate(event); }}>
      {round.questions.map((item, index) => <fieldset className="job-form-section" key={`${item.competency}-${index}`}><legend>{index + 1}. {item.competency}</legend><p>{item.question}</p>
        <label>Candidate response<textarea value={answers[index]?.answer ?? ''} onChange={(event) => setAnswers((current) => current.map((value, i) => i === index ? { ...value, answer: event.target.value } : value))} maxLength={12000} /></label>
        <label>Recruiter notes<textarea value={answers[index]?.recruiter_notes ?? ''} onChange={(event) => setAnswers((current) => current.map((value, i) => i === index ? { ...value, recruiter_notes: event.target.value } : value))} maxLength={4000} /></label>
      </fieldset>)}
      <p className="hr-manual-help">Add a candidate response or recruiter note for each question to create the evidence summary.</p>
      <button className="button button-primary" type="submit" disabled={busy || !canEvaluate}>{busy ? 'Reviewing...' : 'Create evidence summary'}</button>
    </form></details> : null}
    {round?.status === 'completed' && round.conversation?.length ? (
      <details className="result-summary hr-conversation-log">
        <summary>View interview conversation</summary>
        <ol className="hr-conversation-turns">
          {round.conversation.map((turn, index) => (
            <li key={`${turn.speaker}-${index}`} className={`hr-turn is-${turn.speaker}`}>
              <strong>{turn.speaker === 'hr' ? 'AI HR' : 'Candidate'}</strong>
              <p>{turn.text}</p>
            </li>
          ))}
        </ol>
      </details>
    ) : round?.status === 'completed' && round.answers?.length ? (
      <details className="result-summary">
        <summary>View candidate answers</summary>
        <ol>{round.answers.map((answer, index) => <li key={`${answer.competency}-${index}`}><strong>{answer.competency}: {answer.question}</strong><p>{answer.candidate_answer}</p></li>)}</ol>
      </details>
    ) : null}
    {round?.result ? <section className="result-summary"><h3>Model-assisted HR review: {round.result.score}%</h3><p>{round.result.summary}</p><p>Recommendation for recruiter review: {round.result.recommendation.replace(/_/g, ' ')}</p>
      <ul>{round.result.criteria.map((item) => <li key={item.name}><strong>{item.name} — {item.score}%</strong><p>{item.evidence}</p></li>)}</ul>
      <p role="note">{round.review_notice}</p>
    </section> : null}
  </section>;
}
