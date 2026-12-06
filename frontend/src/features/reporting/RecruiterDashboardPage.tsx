import { useCallback, useEffect, useState } from 'react';
import { requestJson } from '../../api';
import RecruiterDashboard, { type Dashboard } from './RecruiterDashboard';

type Decision = 'advance' | 'reject';

export default function RecruiterDashboardPage({ jobId }: { jobId: string }) {
  const [dashboard, setDashboard] = useState<Dashboard>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [decisionNotice, setDecisionNotice] = useState('');

  const loadDashboard = useCallback(async (): Promise<boolean> => {
    setLoading(true);
    setError('');
    try {
      const result = await requestJson<Dashboard>(`/api/recruiter/jobs/${jobId}/dashboard`);
      setDashboard(result);
      return true;
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Could not load recruiter results.');
      return false;
    } finally {
      setLoading(false);
    }
  }, [jobId]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  const submitDecision = async (
    applicationId: string,
    decision: Decision,
    expectedStage: string,
  ) => {
    setDecisionNotice('');
    const result = await requestJson<{
      decision?: string;
      rejection_email_status?: string | null;
      rejection_email_error?: string | null;
    }>(`/api/recruiter/jobs/${jobId}/applications/${applicationId}/decisions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        decision,
        expected_stage: expectedStage,
        idempotency_key: `${applicationId}-${expectedStage}-${decision}-${Date.now()}`,
      }),
    });

    const refreshed = await loadDashboard();
    window.dispatchEvent(new CustomEvent('swifthire:applications-updated'));
    if (!refreshed) {
      setDecisionNotice('Decision saved, but results could not be refreshed.');
      return;
    }

    if (decision === 'reject') {
      if (result.rejection_email_status === 'sent') {
        setDecisionNotice('Candidate rejected and moved to the rejected list. Rejection email sent automatically.');
      } else if (result.rejection_email_status === 'failed') {
        setDecisionNotice(
          `Candidate rejected and moved to the rejected list, but rejection email failed: ${result.rejection_email_error || 'email provider error'}.`,
        );
      } else {
        setDecisionNotice('Candidate rejected and moved to the rejected list.');
      }
    } else {
      setDecisionNotice('Candidate moved to the next round.');
    }
  };

  return (
    <div className="page-view results-view">
      <a className="back-link" href="/recruiter/jobs">← Back to jobs</a>
      {decisionNotice ? <p role="status">{decisionNotice}</p> : null}
      <RecruiterDashboard
        dashboard={dashboard}
        loading={loading && !dashboard}
        error={error}
        onRetry={() => { void loadDashboard(); }}
        onDecision={submitDecision}
      />
    </div>
  );
}
