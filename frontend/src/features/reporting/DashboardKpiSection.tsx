import { useEffect, useMemo, useRef } from 'react';
import Chart from 'chart.js/auto';

type CandidateStageResult = {
  stage_key: string;
  state: string;
  score?: number | null;
};

type DashboardCandidate = {
  application_id: string;
  candidate_name: string;
  status: string;
  current_stage?: string | null;
  rejected_stage?: string | null;
  match_result?: { state?: string; score?: number | null };
  stage_results?: CandidateStageResult[];
};

function isCandidateRejected(item: DashboardCandidate): boolean {
  return item.status === 'rejected' || item.current_stage === 'rejected' || Boolean(item.rejected_stage);
}

type DashboardKpiSectionProps = {
  candidates: DashboardCandidate[];
};

const STAGE_ORDER: Array<{ key: string; label: string }> = [
  { key: 'online_assessment', label: 'CV Screening' },
  { key: 'coding_assessment', label: 'Coding 1' },
  { key: 'coding_assessment_2', label: 'Coding 2' },
  { key: 'ai_interview', label: 'AI Interview' },
  { key: 'hr_round', label: 'HR Round' },
];

export default function DashboardKpiSection({ candidates }: DashboardKpiSectionProps) {
  const pipelineCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const outcomeCanvasRef = useRef<HTMLCanvasElement | null>(null);

  const stats = useMemo(() => {
    const total = candidates.length;
    const activePool = candidates.filter((item) => !isCandidateRejected(item));
    const activeTotal = activePool.length;
    const rejected = candidates.filter(isCandidateRejected).length;
    const accepted = activePool.filter((item) => item.status === 'accepted').length;
    const qualified = activePool.filter(
      (item) =>
        item.status !== 'accepted' &&
        (item.status === 'screening_eligible' || item.status === 'shortlisted' || item.status === 'coding_completed'),
    ).length;
    const inProgress = Math.max(0, activeTotal - accepted - qualified);
    const activeInPipeline = activeTotal - accepted;

    const cvScores = activePool
      .map((item) => item.match_result?.score)
      .filter((score): score is number => typeof score === 'number');
    const codingScores = activePool
      .flatMap((item) => item.stage_results ?? [])
      .filter((stage) => stage.stage_key === 'coding_assessment' || stage.stage_key === 'coding_assessment_2')
      .map((stage) => stage.score)
      .filter((score): score is number => typeof score === 'number');

    const avgCvScore = cvScores.length ? Math.round(cvScores.reduce((acc, s) => acc + s, 0) / cvScores.length) : null;
    const avgCodingScore = codingScores.length
      ? Math.round(codingScores.reduce((acc, s) => acc + s, 0) / codingScores.length)
      : null;

    const stageCounts = STAGE_ORDER.map((stage) => ({
      ...stage,
      count: activePool.filter(
        (item) => item.status !== 'accepted' && item.current_stage === stage.key,
      ).length,
    }));

    return {
      total,
      activeTotal,
      active: activeInPipeline,
      accepted,
      rejected,
      qualified,
      inProgress,
      avgCvScore,
      avgCodingScore,
      rejectionRate: total ? Math.round((rejected / total) * 100) : 0,
      stageCounts,
    };
  }, [candidates]);

  useEffect(() => {
    const canvas = pipelineCanvasRef.current;
    if (!canvas || typeof canvas.getContext !== 'function') return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let chart: Chart | null = null;
    try {
      chart = new Chart(ctx, {
        type: 'bar',
        data: {
          labels: [...stats.stageCounts.map((s) => s.label), 'Selected', 'Rejected'],
          datasets: [
            {
              label: 'Candidates',
              data: [...stats.stageCounts.map((s) => s.count), stats.accepted, stats.rejected],
              backgroundColor: [
                '#3b7a62',
                '#2e6e56',
                '#23604a',
                '#176b52',
                '#10543f',
                '#0f7a3e',
                '#b42b23',
              ],
              borderRadius: 6,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
          },
          scales: {
            y: {
              beginAtZero: true,
              ticks: { stepSize: 1, precision: 0 },
            },
          },
        },
      });
    } catch {
      chart = null;
    }

    return () => {
      chart?.destroy();
    };
  }, [stats]);

  useEffect(() => {
    const canvas = outcomeCanvasRef.current;
    if (!canvas || typeof canvas.getContext !== 'function') return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let chart: Chart | null = null;
    try {
      chart = new Chart(ctx, {
        type: 'doughnut',
        data: {
          labels: ['In Progress', 'Qualified / Shortlisted', 'Selected', 'Rejected'],
          datasets: [
            {
              data: [stats.inProgress, stats.qualified, stats.accepted, stats.rejected],
              backgroundColor: ['#d48806', '#2e7d5b', '#126b41', '#b42b23'],
              borderWidth: 2,
              borderColor: '#ffffff',
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: {
              position: 'bottom',
              labels: { boxWidth: 12, font: { size: 11 } },
            },
          },
        },
      });
    } catch {
      chart = null;
    }

    return () => {
      chart?.destroy();
    };
  }, [stats]);

  return (
    <section className="dashboard-kpi-section" aria-label="Collective KPI statistics">
      <div className="dashboard-kpi-cards">
        <article className="kpi-card">
          <span>Active candidates</span>
          <strong>{stats.activeTotal}</strong>
          <small>{stats.total} total applied</small>
        </article>
        <article className="kpi-card">
          <span>In pipeline</span>
          <strong>{stats.active}</strong>
          <small>In screening, coding, or interview</small>
        </article>
        <article className="kpi-card kpi-card-success">
          <span>Selected</span>
          <strong>{stats.accepted}</strong>
          <small>Completed hiring pipeline</small>
        </article>
        <article className="kpi-card kpi-card-danger">
          <span>Rejected</span>
          <strong>{stats.rejected}</strong>
          <small>{stats.rejectionRate}% rejection rate</small>
        </article>
        <article className="kpi-card">
          <span>Avg CV / Coding</span>
          <strong>
            {stats.avgCvScore !== null ? `${stats.avgCvScore}%` : '—'}
            {' / '}
            {stats.avgCodingScore !== null ? `${stats.avgCodingScore}%` : '—'}
          </strong>
          <small>Mean active candidate scores</small>
        </article>
      </div>

      {stats.total > 0 ? (
        <div className="kpi-charts-grid">
          <div className="kpi-chart-card">
            <div className="kpi-chart-head">
              <h3>Pipeline Distribution</h3>
              <span>Active candidates per round &amp; outcomes</span>
            </div>
            <div className="kpi-chart-canvas-wrap">
              <canvas ref={pipelineCanvasRef} aria-label="Pipeline distribution bar chart" />
            </div>
          </div>
          <div className="kpi-chart-card">
            <div className="kpi-chart-head">
              <h3>Outcome Breakdown</h3>
              <span>Status mix across all candidates</span>
            </div>
            <div className="kpi-chart-canvas-wrap">
              <canvas ref={outcomeCanvasRef} aria-label="Outcome breakdown doughnut chart" />
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
}
