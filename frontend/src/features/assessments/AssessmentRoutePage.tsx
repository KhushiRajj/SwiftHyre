import { useCallback, useEffect, useState } from 'react';
import { requestJson } from '../../api';
import CandidateAssessmentPage, {
  type AssessmentQuestion,
  type CandidateAssessment,
} from './CandidateAssessmentPage';

function parseAssessment(payload: unknown): CandidateAssessment {
  if (typeof payload !== 'object' || payload === null || !('status' in payload)) {
    throw new Error('The assessment response was invalid.');
  }

  if (payload.status === 'submitted') {
    return { status: 'submitted' };
  }

  if (
    payload.status === 'pending_review'
    && 'questions' in payload
    && Array.isArray(payload.questions)
    && payload.questions.every((question: unknown): question is AssessmentQuestion => (
      typeof question === 'object'
      && question !== null
      && 'id' in question
      && typeof question.id === 'string'
      && 'prompt' in question
      && typeof question.prompt === 'string'
      && 'choices' in question
      && Array.isArray(question.choices)
      && question.choices.every((choice: unknown) => typeof choice === 'string')
    ))
  ) {
    return { status: 'pending_review', questions: payload.questions };
  }

  throw new Error('The assessment response was invalid.');
}

export default function AssessmentRoutePage({ token }: { token: string }) {
  const [assessment, setAssessment] = useState<CandidateAssessment>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadAssessment = useCallback(async () => {
    setAssessment(undefined);
    setError('');
    setLoading(true);
    try {
      const payload = await requestJson<unknown>(
        `/api/assessments/${encodeURIComponent(token)}`,
      );
      setAssessment(parseAssessment(payload));
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Could not load the assessment.');
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadAssessment();
  }, [loadAssessment]);

  const submitAssessment = async (answers: Record<string, string>) => {
    const result = await requestJson<{ status: string }>(
      `/api/assessments/${encodeURIComponent(token)}/submit`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ answers }),
      },
    );
    if (result.status !== 'submitted') {
      throw new Error('The assessment could not be submitted.');
    }
    setAssessment({ status: 'submitted' });
  };

  return (
    <>
      {loading ? <main><p role="status">Loading assessment...</p></main> : null}
      {error ? (
        <main>
          <section>
            <p role="alert">{error}</p>
            <button type="button" onClick={() => { void loadAssessment(); }}>Retry</button>
          </section>
        </main>
      ) : null}
      {!loading && !error && assessment ? (
        <CandidateAssessmentPage assessment={assessment} onSubmit={submitAssessment} />
      ) : null}
    </>
  );
}
