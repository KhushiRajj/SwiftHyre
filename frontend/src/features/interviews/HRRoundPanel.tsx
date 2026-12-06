import { useEffect, useState } from 'react';
import { requestJson } from '../../api';

type HrRound = {
  status: 'not_started' | 'prepared' | 'completed';
  questions?: Array<{ question: string; competency: string }>;
  answers?: Array<{ question: string; competency: string; candidate_answer: string; recruiter_notes: string }>;
  result?: { score: number; summary: string; recommendation: string; criteria: Array<{ name: string; score: number; evidence: string }> } | null;
  review_notice?: string;
};

export default function HRRoundPanel({ jobId, applicationId }: { jobId: string; applicationId: string }) {
  const [round, setRound] = useState<HrRound>();
  const [answers, setAnswers] = useState<Array<{ answer: string; recruiter_notes: string }>>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const base = `/api/recruiter/jobs/${encodeURIComponent(jobId)}/applications/${encodeURIComponent(applicationId)}/hr-round`;

  const load = () => requestJson<HrRound>(base).then((data) => {
    setRound(data);
    setAnswers(data.questions?.map((_, index) => ({
      answer: data.answers?.[index]?.candidate_answer ?? '',
      recruiter_notes: data.answers?.[index]?.recruiter_notes ?? '',
    })) ?? []);
  }).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load HR round.'));
  useEffect(() => { void load(); }, [base]);

  const prepare = async () => {
    setBusy(true); setError('');
    try {
      const prepared = await requestJson<HrRound>(`${base}/prepare`, { method: 'POST' });
      setRound(prepared);
      setAnswers(prepared.questions?.map(() => ({ answer: '', recruiter_notes: '' })) ?? []);
    }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not prepare questions.'); }
    finally { setBusy(false); }
  };
  const evaluate = async (event: React.FormEvent) => {
    event.preventDefault(); setBusy(true); setError('');
    try { setRound(await requestJson<HrRound>(`${base}/evaluate`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ answers }) })); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not evaluate HR notes.'); }
    finally { setBusy(false); }
  };

  return <section className="jobs-panel hr-round-panel">
    <div className="panel-heading"><div><p className="section-eyebrow">Recruiter-led interview</p><h2>HR round assistant</h2><p>Use these prompts in your interview, then enter the candidate’s answers or your notes for a model-generated evidence summary.</p></div></div>
    {error ? <p role="alert">{error}</p> : null}
    {!round?.questions?.length ? <button className="button button-primary" type="button" onClick={() => void prepare()} disabled={busy}>{busy ? 'Preparing…' : 'Generate HR questions'}</button> : null}
    {round?.questions?.length && round.status !== 'completed' ? <form onSubmit={(event) => { void evaluate(event); }}>
      {round.questions.map((item, index) => <fieldset className="job-form-section" key={`${item.competency}-${index}`}><legend>{index + 1}. {item.competency}</legend><p>{item.question}</p>
        <label>Candidate response<textarea value={answers[index]?.answer ?? ''} onChange={(event) => setAnswers((current) => current.map((value, i) => i === index ? { ...value, answer: event.target.value } : value))} maxLength={12000} /></label>
        <label>Recruiter notes<textarea value={answers[index]?.recruiter_notes ?? ''} onChange={(event) => setAnswers((current) => current.map((value, i) => i === index ? { ...value, recruiter_notes: event.target.value } : value))} maxLength={4000} /></label>
      </fieldset>)}
      <button className="button button-primary" type="submit" disabled={busy}>{busy ? 'Reviewing…' : 'Create evidence summary'}</button>
    </form> : null}
    {round?.result ? <section className="result-summary"><h3>Model-assisted HR review: {round.result.score}%</h3><p>{round.result.summary}</p><p>Recommendation for recruiter review: {round.result.recommendation.replace(/_/g, ' ')}</p>
      <ul>{round.result.criteria.map((item) => <li key={item.name}><strong>{item.name} — {item.score}%</strong><p>{item.evidence}</p></li>)}</ul>
      <p role="note">{round.review_notice}</p>
    </section> : null}
    {round?.status === 'completed' ? <button className="button button-secondary" type="button" onClick={() => void prepare()} disabled={busy}>Prepare a new HR round</button> : null}
  </section>;
}
