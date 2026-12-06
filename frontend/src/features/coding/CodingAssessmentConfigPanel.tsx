import { useEffect, useState } from 'react';
import { requestJson } from '../../api';

export type PlaylogixAssessment = {
  provider_assessment_id: string;
  assessment_link: string;
  difficulty_level: string;
  dsa_count: number;
  aptitude: boolean;
  status: 'invited' | 'email_failed' | 'completed' | 'cancelled';
  email_status?: string;
  email_error?: string | null;
  created_at?: string;
  synced_at?: string;
  stage?: string;
};

type CodingAssessmentConfigPanelProps = {
  jobId: string;
  applicationId: string;
  playlogixAssessment?: PlaylogixAssessment | null;
  onUpdated?: () => void | Promise<void>;
};

export default function CodingAssessmentConfigPanel({
  jobId,
  applicationId,
  playlogixAssessment,
  onUpdated,
}: CodingAssessmentConfigPanelProps) {
  const [assessment, setAssessment] = useState<PlaylogixAssessment | null>(playlogixAssessment ?? null);
  const [difficultyLevel, setDifficultyLevel] = useState(
    playlogixAssessment?.difficulty_level ?? 'medium',
  );
  const [dsaCount, setDsaCount] = useState(playlogixAssessment?.dsa_count ?? 2);
  const [aptitude, setAptitude] = useState(playlogixAssessment?.aptitude ?? true);
  const [plxBusy, setPlxBusy] = useState(false);
  const [plxError, setPlxError] = useState('');
  const [plxMessage, setPlxMessage] = useState('');

  useEffect(() => {
    setAssessment(playlogixAssessment ?? null);
  }, [playlogixAssessment]);

  const generateAndEmail = async () => {
    setPlxBusy(true);
    setPlxError('');
    setPlxMessage('');
    try {
      const result = await requestJson<{ status: string; error?: string | null; playlogix_assessment: PlaylogixAssessment }>(
        `/api/recruiter/jobs/${encodeURIComponent(jobId)}/applications/${encodeURIComponent(applicationId)}/playlogix/assessment`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ difficulty_level: difficultyLevel, dsa_count: Number(dsaCount), aptitude }),
        },
      );
      setAssessment(result.playlogix_assessment);
      if (result.status === 'failed') {
        setPlxError(result.error || 'Could not send Playlogix assessment email.');
      } else {
        setPlxMessage('Playlogix assessment link generated and emailed.');
      }
      await onUpdated?.();
    } catch (cause) {
      setPlxError(cause instanceof Error ? cause.message : 'Could not generate Playlogix assessment link.');
    } finally {
      setPlxBusy(false);
    }
  };

  const syncResults = async () => {
    setPlxBusy(true);
    setPlxError('');
    setPlxMessage('');
    try {
      const result = await requestJson<{ status: string; in_progress?: boolean; message?: string; external_coding_result?: { score?: number } | null; playlogix_assessment: PlaylogixAssessment }>(
        `/api/recruiter/jobs/${encodeURIComponent(jobId)}/applications/${encodeURIComponent(applicationId)}/playlogix/sync`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({}),
        },
      );
      setAssessment(result.playlogix_assessment);
      await onUpdated?.();
      if (result.message) {
        setPlxMessage(result.message);
      } else if (result.in_progress) {
        setPlxMessage('Playlogix assessment is still in progress.');
      } else if (result.external_coding_result?.score != null) {
        setPlxMessage(`Playlogix results synced and saved (${result.external_coding_result.score}%).`);
      } else {
        setPlxMessage('Playlogix results synced.');
      }
    } catch (cause) {
      setPlxError(cause instanceof Error ? cause.message : 'Could not sync Playlogix results.');
    } finally {
      setPlxBusy(false);
    }
  };

  return (
    <section className="jobs-panel coding-assessment-config">
      <div className="playlogix-controls">
        <div className="playlogix-header">
          <p className="section-eyebrow">Playlogix integration</p>
          <h3>Playlogix Coding Assessment</h3>
          <p>Generate a candidate link, email it automatically, and sync the Playlogix score when finished.</p>
        </div>

        <div className="job-form-grid">
          <label>
            Difficulty Level
            <select value={difficultyLevel} onChange={(event) => setDifficultyLevel(event.target.value)}>
              <option value="easy">Easy</option>
              <option value="medium">Medium</option>
              <option value="hard">Hard</option>
            </select>
          </label>
          <label>
            DSA Questions
            <input type="number" min={1} max={10} value={dsaCount} onChange={(event) => setDsaCount(Number(event.target.value))} />
          </label>
        </div>

        <label className="playlogix-checkbox">
          <input type="checkbox" checked={aptitude} onChange={(event) => setAptitude(event.target.checked)} />
          <span>Include Aptitude</span>
        </label>

        {assessment ? (
          <div className="playlogix-status">
            <p>Assessment link: <a href={assessment.assessment_link} target="_blank" rel="noreferrer">{assessment.assessment_link}</a></p>
            <p>Status: <strong>{assessment.status}</strong> | Email status: <strong>{assessment.email_status ?? (assessment.status === 'email_failed' ? 'failed' : 'sent')}</strong></p>
            {assessment.email_error ? <p className="status-error">{assessment.email_error}</p> : null}
          </div>
        ) : null}

        {plxError ? <p role="alert" className="status-error">{plxError}</p> : null}
        {plxMessage ? <p role="status">{plxMessage}</p> : null}

        <div className="stage-actions">
          {!assessment ? (
            <button className="button button-primary" type="button" disabled={plxBusy} onClick={() => { void generateAndEmail(); }}>
              {plxBusy ? 'Generating…' : 'Generate & Email Playlogix Link'}
            </button>
          ) : null}
          {assessment?.status === 'email_failed' ? (
            <button className="button button-primary" type="button" disabled={plxBusy} onClick={() => { void generateAndEmail(); }}>
              {plxBusy ? 'Retrying…' : 'Retry Email'}
            </button>
          ) : null}
          {assessment && (assessment.status === 'invited' || assessment.status === 'completed') ? (
            <button className="button button-secondary" type="button" disabled={plxBusy} onClick={() => { void syncResults(); }}>
              {plxBusy ? 'Syncing…' : 'Sync Playlogix Results'}
            </button>
          ) : null}
        </div>
      </div>
    </section>
  );
}
