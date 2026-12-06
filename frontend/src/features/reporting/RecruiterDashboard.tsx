import { useState } from 'react';
import DashboardKpiSection from './DashboardKpiSection';

type Criterion = {
  name: string;
  score?: number | null;
  evidence?: string;
  summary?: string | null;
};

type ResultState = 'pending' | 'completed' | 'failed' | 'unavailable' | 'not_configured';

type MatchResult = {
  state?: ResultState;
  score?: number | null;
  criteria?: Criterion[];
  summary?: string | null;
};

type StageResult = {
  stage_key: string;
  state: ResultState;
  score?: number | null;
  criteria?: Criterion[];
  summary?: string | null;
};

type Candidate = {
  application_id: string;
  candidate_name: string;
  status: string;
  current_stage?: string | null;
  rejected_stage?: string | null;
  rejection_email_status?: string | null;
  rejection_email_error?: string | null;
  match_result?: MatchResult;
  stage_results?: StageResult[];
  decision_history?: Array<{ decision: string; expected_stage: string; timestamp?: string }>;
  available_actions?: Array<{ decision: 'advance' | 'reject'; expected_stage: string }>;
  notification_states?: Record<string, string>;
};

export type Dashboard = {
  job: { id: string; title: string; status: string; recommendation_threshold?: number; screening_threshold?: number };
  counts: { total: number; active?: number; rejected?: number; by_status: Record<string, number> };
  candidates: Candidate[];
};

type ViewMode = 'grid' | 'list' | 'modal';

type RecruiterDashboardProps = {
  loading?: boolean;
  error?: string;
  dashboard?: Dashboard;
  onRetry?: () => void;
  onDecision?: (
    applicationId: string,
    decision: 'advance' | 'reject',
    expectedStage: string,
  ) => Promise<void>;
};

function formatDecisionLabel(decision: string) {
  return decision.charAt(0).toUpperCase() + decision.slice(1);
}

function actionLabel(action: { decision: 'advance' | 'reject'; expected_stage: string }) {
  if (action.decision === 'advance' && action.expected_stage === 'online_assessment') return 'Advance to coding round 1';
  if (action.decision === 'advance') return 'Advance to next stage';
  return 'Reject';
}

function formatLabel(value: string) {
  const labels: Record<string, string> = {
    online_assessment: 'CV screening',
    coding_assessment: 'Coding round 1',
    coding_assessment_2: 'Coding round 2',
    ai_interview: 'AI interview',
    hr_round: 'HR round',
    pending_review: 'Pending review',
    not_configured: 'Not configured',
    rejected: 'Rejected',
  };
  return labels[value] ?? value.replace(/_/g, ' ').replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function ScoreBadge({ score }: { score: number | null | undefined }) {
  if (score == null) return null;

  return <strong>{score}%</strong>;
}

export default function RecruiterDashboard({
  loading = false,
  error,
  dashboard,
  onRetry,
  onDecision,
}: RecruiterDashboardProps) {
  const [viewMode, setViewMode] = useState<ViewMode>('grid');
  const [lastBaseView, setLastBaseView] = useState<'grid' | 'list'>('grid');
  const [modalCandidateId, setModalCandidateId] = useState('');
  const [pendingDecision, setPendingDecision] = useState<{
    applicationId: string;
    decision: 'advance' | 'reject';
    expectedStage: string;
  } | null>(null);
  const [decisionError, setDecisionError] = useState('');
  const [submittingDecision, setSubmittingDecision] = useState(false);

  const confirmDecision = async () => {
    if (!pendingDecision || !onDecision) return;

    setDecisionError('');
    setSubmittingDecision(true);
    try {
      await onDecision(
        pendingDecision.applicationId,
        pendingDecision.decision,
        pendingDecision.expectedStage,
      );
      setPendingDecision(null);
    } catch (cause) {
      setDecisionError(cause instanceof Error ? cause.message : 'The decision could not be saved.');
    } finally {
      setSubmittingDecision(false);
    }
  };

  if (loading) {
    return <section className="dashboard-state"><p role="status">Loading results...</p></section>;
  }

  if (error) {
    return (
      <section className="dashboard-state">
        <p role="alert">{error}</p>
        {onRetry ? <button type="button" onClick={onRetry}>Retry</button> : null}
      </section>
    );
  }

  const isCandidateRejected = (candidate: Candidate) =>
    candidate.status === 'rejected' || candidate.current_stage === 'rejected' || Boolean(candidate.rejected_stage);

  const candidates = dashboard?.candidates ?? [];
  const activeCandidates = candidates.filter((candidate) => !isCandidateRejected(candidate));
  const rejectedCount = candidates.filter(isCandidateRejected).length;
  const activeCount = activeCandidates.length;
  const modalCandidate =
    activeCandidates.find((candidate) => candidate.application_id === modalCandidateId) ??
    activeCandidates[0] ??
    null;
  const modalIndex = modalCandidate
    ? activeCandidates.findIndex((candidate) => candidate.application_id === modalCandidate.application_id)
    : -1;

  const openModalFor = (applicationId?: string) => {
    if (viewMode === 'grid' || viewMode === 'list') {
      setLastBaseView(viewMode);
    }
    const target = activeCandidates.find((candidate) => candidate.application_id === applicationId) ?? activeCandidates[0];
    setModalCandidateId(target?.application_id ?? '');
    setViewMode('modal');
  };

  const renderDecisionButtons = (candidate: Candidate) => {
    const actions = candidate.available_actions ?? [];
    if (actions.length === 0) return null;

    return (
      <div className="dashboard-action-buttons">
        {actions.map((action) => {
          const isConfirming =
            pendingDecision &&
            pendingDecision.applicationId === candidate.application_id &&
            pendingDecision.decision === action.decision &&
            pendingDecision.expectedStage === action.expected_stage;

          if (isConfirming) {
            return (
              <span className="decision-confirm-inline" key={`${candidate.application_id}-${action.decision}`}>
                <p>Confirm {actionLabel(action).toLowerCase()} for {candidate.candidate_name}?</p>
                <button
                  type="button"
                  className={action.decision === 'reject' ? 'button button-danger' : 'button button-primary'}
                  disabled={submittingDecision}
                  onClick={() => { void confirmDecision(); }}
                >
                  Confirm {actionLabel(action).toLowerCase()}
                </button>
                <button
                  type="button"
                  className="button button-secondary"
                  disabled={submittingDecision}
                  onClick={() => {
                    setPendingDecision(null);
                    setDecisionError('');
                  }}
                >
                  Cancel
                </button>
              </span>
            );
          }

          return (
            <button
              key={`${candidate.application_id}-${action.decision}`}
              type="button"
              className={action.decision === 'reject' ? 'button button-danger' : 'button button-primary'}
              disabled={submittingDecision}
              onClick={() =>
                setPendingDecision({
                  applicationId: candidate.application_id,
                  decision: action.decision,
                  expectedStage: action.expected_stage,
                })
              }
            >
              {actionLabel(action)}
            </button>
          );
        })}
      </div>
    );
  };

  const renderCandidateCard = (candidate: Candidate, inModal = false) => {
    const matchResult = candidate.match_result ?? { state: 'pending', score: null, criteria: [], summary: null };
    const stageResults = candidate.stage_results ?? [];
    const notificationStates = candidate.notification_states ?? {};
    const statusPillClass = candidate.status === 'accepted' ? 'status-pill status-published' : 'status-pill';

    return (
      <article
        className={`candidate-card${inModal ? ' candidate-card-modal' : ''}`}
        key={candidate.application_id}
      >
        <div className="candidate-card-top">
          <div>
            <h2>{candidate.candidate_name}</h2>
            <div className="candidate-card-meta">
              <span className={statusPillClass}>{formatLabel(candidate.status)}</span>
              <span>Current phase: {formatLabel(candidate.current_stage ?? 'unassigned')}</span>
            </div>
          </div>
          {!inModal ? (
            <button
              type="button"
              className="button button-secondary button-small"
              onClick={() => openModalFor(candidate.application_id)}
            >
              Full modal
            </button>
          ) : null}
        </div>

        <section>
          <h3>CV match estimate</h3>
          <p>State: {formatLabel(matchResult.state ?? 'pending')}</p>
          <ScoreBadge score={matchResult.score ?? null} />
          {matchResult.criteria && matchResult.criteria.length > 0 ? (
            <ul>
              {matchResult.criteria.map((criterion) => (
                <li key={`${candidate.application_id}-${criterion.name}`}>
                  <strong>{criterion.name}</strong>
                  <ScoreBadge score={criterion.score} />
                  <p>{criterion.evidence}</p>
                  <small>{criterion.summary ?? criterion.evidence}</small>
                </li>
              ))}
            </ul>
          ) : null}
          {matchResult.summary ? <p>{matchResult.summary}</p> : null}
        </section>

        <section>
          <h3>Stage results</h3>
          {stageResults.length > 0 ? (
            <ul>
              {stageResults.map((stage) => (
                <li key={`${candidate.application_id}-${stage.stage_key}`}>
                  <strong>{formatLabel(stage.stage_key)}</strong>
                  <p>{formatLabel(stage.stage_key)}: {formatLabel(stage.state)}</p>
                  <ScoreBadge score={stage.score ?? null} />
                  <p>{stage.summary ?? 'No summary yet.'}</p>
                  {stage.criteria && stage.criteria.length > 0 ? (
                    <ul>
                      {stage.criteria.map((criterion) => (
                        <li key={`${candidate.application_id}-${stage.stage_key}-${criterion.name}`}>
                          <strong>{criterion.name}</strong>
                          <ScoreBadge score={criterion.score} />
                          <p>{criterion.evidence}</p>
                          {criterion.summary ? <small>{criterion.summary}</small> : null}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : (
            <p>No stage results yet.</p>
          )}
        </section>

        <section>
          <h3>Recruiter decision</h3>
          {candidate.decision_history && candidate.decision_history.length > 0 ? (
            <ul>
              {candidate.decision_history.map((decision, index) => (
                <li key={`${candidate.application_id}-decision-${index}`}>
                  {formatDecisionLabel(decision.decision)} — {formatLabel(decision.expected_stage)}
                  {decision.timestamp ? ` (${decision.timestamp})` : ''}
                </li>
              ))}
            </ul>
          ) : (
            <p>No recruiter decisions yet.</p>
          )}

          {renderDecisionButtons(candidate)}
          {decisionError ? <p role="alert">{decisionError}</p> : null}
        </section>

        <section>
          <h3>Notifications</h3>
          {Object.entries(notificationStates).length > 0 ? (
            <ul>
              {Object.entries(notificationStates).map(([stage, state]) => (
                <li key={`${candidate.application_id}-notification-${stage}`}>
                  {stage}: {state}
                </li>
              ))}
            </ul>
          ) : (
            <p>No notifications.</p>
          )}
        </section>
      </article>
    );
  };

  const renderListRow = (candidate: Candidate) => {
    const cvScore = candidate.match_result?.score;
    const codingStage = (candidate.stage_results ?? []).find(
      (stage) => stage.stage_key === 'coding_assessment' && stage.score != null,
    );

    return (
      <li className="dashboard-list-row" key={candidate.application_id}>
        <div className="dashboard-list-main">
          <div className="job-title-line">
            <h3>{candidate.candidate_name}</h3>
            <span className={`status-pill ${candidate.status === 'accepted' ? 'status-published' : ''}`}>
              {formatLabel(candidate.status)}
            </span>
          </div>
          <p>
            Phase: {formatLabel(candidate.current_stage ?? 'unassigned')}
            {cvScore != null ? ` | CV ${cvScore}%` : ''}
            {codingStage?.score != null ? ` | Coding ${codingStage.score}%` : ''}
          </p>
        </div>
        <div className="dashboard-list-actions">
          <button
            type="button"
            className="button button-secondary button-small"
            onClick={() => openModalFor(candidate.application_id)}
          >
            Full modal
          </button>
          {renderDecisionButtons(candidate)}
        </div>
      </li>
    );
  };

  return (
    <main className="dashboard-page">
      <header className="page-heading dashboard-heading">
        <div>
          <p className="section-eyebrow">Hiring pipeline</p>
          <h1>{dashboard?.job?.title ?? 'Job project overview'}</h1>
          <p className="page-description">Candidates need a {dashboard?.job?.screening_threshold ?? 75}% CV match to advance to coding round 1.</p>
        </div>
        <div className="dashboard-header-counts">
          <div className="candidate-count" aria-label="Active candidates count"><strong>{activeCount}</strong><span>Candidates</span></div>
          <div className="candidate-count candidate-count-rejected" aria-label="Rejected candidates count"><strong>{rejectedCount}</strong><span>Rejected</span></div>
        </div>
      </header>

      {candidates.length > 0 ? <DashboardKpiSection candidates={candidates} /> : null}

      {candidates.length === 0 ? (
        <section className="empty-state"><span className="empty-state-mark">C</span><h2>No candidates yet</h2><p>Applications for this role will appear here as candidates apply.</p></section>
      ) : (
        <>
          <div className="dashboard-toolbar">
            <p className="dashboard-toolbar-label">
              Showing <strong>{activeCandidates.length}</strong> active
              {rejectedCount > 0 ? (
                <>
                  {' · '}
                  {dashboard?.job?.id ? (
                    <a className="toolbar-rejected-link" href={`/recruiter/jobs/${dashboard.job.id}/rejected`}>
                      {rejectedCount} Rejected
                    </a>
                  ) : (
                    <span className="rejected-count-text">{rejectedCount} rejected</span>
                  )}
                </>
              ) : null}
            </p>
            <div className="view-mode-switcher" role="group" aria-label="Dashboard view mode">
              <button
                type="button"
                aria-pressed={viewMode === 'grid'}
                className={`button button-small ${viewMode === 'grid' ? 'button-primary' : 'button-secondary'}`}
                onClick={() => {
                  setLastBaseView('grid');
                  setViewMode('grid');
                }}
              >
                Grid view
              </button>
              <button
                type="button"
                aria-pressed={viewMode === 'list'}
                className={`button button-small ${viewMode === 'list' ? 'button-primary' : 'button-secondary'}`}
                onClick={() => {
                  setLastBaseView('list');
                  setViewMode('list');
                }}
              >
                List view
              </button>
              <button
                type="button"
                aria-pressed={viewMode === 'modal'}
                className={`button button-small ${viewMode === 'modal' ? 'button-primary' : 'button-secondary'}`}
                onClick={() => openModalFor(modalCandidate?.application_id)}
              >
                Full modal
              </button>
            </div>
          </div>

          {viewMode === 'list' ? (
            activeCandidates.length > 0 ? (
              <section className="jobs-panel">
                <ul className="dashboard-list">{activeCandidates.map(renderListRow)}</ul>
              </section>
            ) : (
              <section className="empty-state"><h2>No active candidates</h2><p>All candidates have been finalized. Review rejected candidates in the Rejected tab.</p></section>
            )
          ) : viewMode === 'grid' ? (
            activeCandidates.length > 0 ? (
              <div className="dashboard-candidates-grid">
                {activeCandidates.map((candidate) => renderCandidateCard(candidate))}
              </div>
            ) : (
              <section className="empty-state"><h2>No active candidates</h2><p>All candidates have been finalized. Review rejected candidates in the Rejected tab.</p></section>
            )
          ) : null}

          {viewMode === 'modal' ? (
            <div className="portal-modal-backdrop dashboard-modal-backdrop" role="dialog" aria-modal="true" aria-label={modalCandidate ? `Candidate overview: ${modalCandidate.candidate_name}` : 'Active candidate overview'}>
              <div className="dashboard-full-modal">
                <header className="dashboard-full-modal-header">
                  {modalCandidate ? (
                    <div className="dashboard-modal-nav">
                      <button
                        type="button"
                        className="button button-secondary button-small"
                        disabled={modalIndex <= 0}
                        onClick={() => {
                          if (modalIndex > 0) setModalCandidateId(activeCandidates[modalIndex - 1].application_id);
                        }}
                      >
                        ← Prev
                      </button>
                      <select
                        aria-label="Select candidate in full modal"
                        value={modalCandidate.application_id}
                        onChange={(event) => setModalCandidateId(event.target.value)}
                      >
                        {activeCandidates.map((candidate) => (
                          <option key={candidate.application_id} value={candidate.application_id}>
                            {candidate.candidate_name} ({formatLabel(candidate.current_stage ?? candidate.status)})
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        className="button button-secondary button-small"
                        disabled={modalIndex < 0 || modalIndex >= activeCandidates.length - 1}
                        onClick={() => {
                          if (modalIndex < activeCandidates.length - 1) setModalCandidateId(activeCandidates[modalIndex + 1].application_id);
                        }}
                      >
                        Next →
                      </button>
                    </div>
                  ) : (
                    <strong>Active candidates (0)</strong>
                  )}
                  <button
                    type="button"
                    className="button button-secondary button-small"
                    onClick={() => setViewMode(lastBaseView)}
                  >
                    Close modal
                  </button>
                </header>
                <div className="dashboard-full-modal-body">
                  {modalCandidate ? (
                    renderCandidateCard(modalCandidate, true)
                  ) : (
                    <section className="empty-state">
                      <h2>No active candidates remaining</h2>
                      <p>Rejected candidates are excluded from active modal review and moved to the Rejected tab.</p>
                    </section>
                  )}
                </div>
              </div>
            </div>
          ) : null}
        </>
      )}
    </main>
  );
}
