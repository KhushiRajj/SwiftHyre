type ScreeningResult = {
  score: number | null;
  criteria: Array<{ name: string; score: number; evidence: string; reason: string }>;
  summary: string;
  status: string;
  method?: string;
  eligible?: boolean;
};

type Application = {
  id: string;
  applicant_name: string;
  email: string;
  status: string;
  screening?: ScreeningResult;
  screening_threshold?: number;
};

export default function ApplicationReviewPage({ application }: { application: Application }) {
  const screening = application.screening ?? {
    score: null,
    criteria: [],
    summary: 'No screening result yet.',
    status: 'screening_failed' as const,
  };
  const threshold = application.screening_threshold ?? 75;

  return (
    <section>
      <h2>Application review</h2>
      <p>{application.applicant_name}</p>
      <p>{application.email}</p>
      <p>{screening.method === 'model' ? 'AI CV screen' : screening.method === 'keyword_fallback' ? 'Keyword fallback (AI provider unavailable)' : 'Screening not run'}</p>
      <strong>{screening.score === null ? '—' : `${screening.score}%`}</strong>
      <p>{screening.status !== 'ok' ? 'Run the AI screen before advancing. A recruiter can still review the full CV manually.' : screening.eligible ? `Meets the ${threshold}% match threshold. This candidate can advance to coding round 1.` : `Below the ${threshold}% match threshold. Reject this application or review the full CV manually.`}</p>
      {screening.criteria.length > 0 ? (
        <ul>
          {screening.criteria.map((criterion) => (
            <li key={criterion.name}>
              <h3>{criterion.name}</h3>
              <p>{criterion.evidence}</p>
              <p>{criterion.reason}</p>
            </li>
          ))}
        </ul>
      ) : null}
      <p>{screening.summary}</p>
    </section>
  );
}
