import { lazy, Suspense, useCallback, useEffect, useState, type ReactNode } from 'react';
import './styles/base.css';
import './styles/app.css';
const CandidateCodingPage = lazy(() => import('./features/coding/CandidateCodingPage'));
const CodingAssessmentConfigPanel = lazy(() => import('./features/coding/CodingAssessmentConfigPanel'));
const AssessmentRoutePage = lazy(() => import('./features/assessments/AssessmentRoutePage'));
const ChallengeEditor = lazy(() => import('./features/coding/ChallengeEditor'));
const AuthPage = lazy(() => import('./features/auth/AuthPage'));
import { requestJson } from './api';
const JobListPage = lazy(() => import('./features/jobs/JobListPage'));
const RecruiterDashboardPage = lazy(() => import('./features/reporting/RecruiterDashboardPage'));
const JobEditor = lazy(() => import('./features/jobs/JobEditor'));
const PublicJobPage = lazy(() => import('./features/jobs/PublicJobPage'));
const ApplicationForm = lazy(() => import('./features/applications/ApplicationForm'));
const ApplicationReviewPage = lazy(() => import('./features/applications/ApplicationReviewPage'));
const ApplicantPortal = lazy(() => import('./features/applicants/ApplicantPortal'));
const CandidateVoiceInterviewPage = lazy(() => import('./features/interviews/CandidateVoiceInterviewPage'));
const HRRoundPanel = lazy(() => import('./features/interviews/HRRoundPanel'));
const DevEmailOutboxPage = lazy(() => import('./features/notifications/DevEmailOutboxPage'));
import type { PlaylogixAssessment } from './features/coding/CodingAssessmentConfigPanel';
import type { JobSummary } from './features/jobs/JobListPage';
import type { EditableJob } from './features/jobs/JobEditor';
import { CandidateShell, RecruiterShell, ThemeToggle } from './layouts/AppShells';
import BrandMark from './components/BrandMark';

type PublicChallenge = {
  id: string;
  title: string;
  prompt: string;
  allowed_languages: string[];
  public_test_cases: Array<{ input: string; expected_output: string }>;
};

type SubmissionResponse = {
  status: string;
  score?: number;
  message?: string;
};

type JobDetails = { id: string; title: string; description: string; status: 'draft' | 'published' | 'closed'; public_slug: string; company_name?: string; company_website?: string; company_linkedin?: string; openings_count?: number; application_deadline?: string };
type AuthUser = { id: string; name: string; company_name?: string; email: string; role: 'recruiter' | 'applicant'; email_verified: boolean };
type ApplicationDetails = { id: string; applicant_name: string; email: string; status: string; current_stage: string; rejected_stage?: string | null; rejection_email_status?: string | null; rejection_email_error?: string | null; acceptance_email_status?: string | null; acceptance_email_error?: string | null; screening?: { score: number | null; eligible?: boolean; criteria: Array<{ name: string; score: number; evidence: string; reason: string }>; summary: string; status: string }; resume_extraction_status?: 'ready' | 'failed' | 'pending'; resume_extraction_error?: string | null; resume_extracted_text?: string | null; shortlist_email_status?: string | null; eligibility_email_status?: string | null; external_coding_result?: { score: number; summary?: string } | null; external_coding_results?: Record<string, { score: number; summary?: string } | null> | null; playlogix_assessment?: PlaylogixAssessment | null; hr_round?: { status?: string; result?: { score?: number } | null } | null; recommendation_threshold?: number; screening_threshold?: number };

function RecruiterChallengeRoute({ jobId }: { jobId: string }) {
  const [saved, setSaved] = useState(false);

  return (
    <main>
      <h1>SwiftHyre</h1>
      <h2>Create coding challenge</h2>
      <ChallengeEditor
        onSave={async (challenge) => {
          await requestJson(`/api/recruiter/jobs/${jobId}/coding-challenges`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(challenge),
          });
          setSaved(true);
        }}
      />
      {saved ? <p role="status">Challenge saved.</p> : null}
    </main>
  );
}

function navigateTo(path: string) {
  window.history.pushState({}, '', path);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

function RecruiterAuthRoute({ onAuthenticated }: { onAuthenticated?: () => void }) {
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(null);
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    requestJson<AuthUser>('/api/auth/me')
      .then((user) => {
        if (user.role === 'recruiter' && user.email_verified) {
          if (onAuthenticated) onAuthenticated();
          else navigateTo('/recruiter');
        } else {
          setCurrentUser(user);
        }
      })
      .catch(() => setCurrentUser(null))
      .finally(() => setChecking(false));
  }, [onAuthenticated]);

  const switchToRecruiter = async () => {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' });
    setCurrentUser(null);
  };

  return (
    <div className="auth-screen">
      <aside className="auth-pitch">
        <a className="brand-lockup" href="/">
          <span className="brand-mark"><BrandMark size={38} /></span>
          <span><strong>SwiftHyre</strong><small>Recruiter portal</small></span>
        </a>
        <div className="auth-pitch-copy">
          <p className="landing-eyebrow">Recruiter workspace</p>
          <h2>Make every hiring decision with more clarity.</h2>
          <p>Create roles, run AI CV screening, manage PlayLogix coding rounds, and review HR interviews in one dedicated workspace.</p>
          <div className="auth-pitch-points">
            <span>Dedicated recruiter-only session and dashboard</span>
            <span>Automated PlayLogix coding assessment links &amp; sync</span>
            <span>Automatic HR invitations and recruiter reviewed round summaries</span>
          </div>
        </div>
        <p className="auth-footnote">Need the candidate view instead? <a href="/applicants/login">Open Candidate Portal</a></p>
      </aside>
      <div className="auth-panel">
        <ThemeToggle />
        {checking ? (
          <p role="status">Checking session…</p>
        ) : currentUser && currentUser.role !== 'recruiter' ? (
          <div className="portal-modal surface-card" role="dialog" aria-modal="true" aria-labelledby="recruiter-switch-title">
            <p className="section-eyebrow">Session mismatch</p>
            <h2 id="recruiter-switch-title">Candidate account active</h2>
            <p>You are currently signed in as a candidate ({currentUser.email}). Switch to a recruiter account to continue.</p>
            <div className="portal-modal-actions">
              <button type="button" className="button button-primary" onClick={() => { void switchToRecruiter(); }}>
                Switch to Recruiter Account
              </button>
              <a className="button button-secondary" href="/applicants">Go to Candidate Portal</a>
            </div>
          </div>
        ) : (
          <AuthPage
            lockedRole="recruiter"
            initialMode="login"
            onSuccess={() => {
              if (onAuthenticated) onAuthenticated();
              else navigateTo('/recruiter');
            }}
          />
        )}
      </div>
    </div>
  );
}

function CandidateAuthRoute() {
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(null);
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    requestJson<AuthUser>('/api/auth/me')
      .then((user) => {
        if (user.role === 'applicant' && user.email_verified) {
          const next = new URLSearchParams(window.location.search).get('next') ?? '';
          const safeNext = next.startsWith('/jobs/') || next === '/candidate/applications' ? next : '';
          navigateTo(safeNext || '/applicants');
        } else {
          setCurrentUser(user);
        }
      })
      .catch(() => setCurrentUser(null))
      .finally(() => setChecking(false));
  }, []);

  const switchToCandidate = async () => {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' });
    setCurrentUser(null);
  };

  return (
    <div className="auth-screen auth-screen-candidate">
      <aside className="auth-pitch auth-pitch-candidate">
        <a className="brand-lockup" href="/">
          <span className="brand-mark"><BrandMark size={38} /></span>
          <span><strong>SwiftHyre</strong><small>Candidate portal</small></span>
        </a>
        <div className="auth-pitch-copy">
          <p className="landing-eyebrow">Candidate portal</p>
          <h2>One calm space for every application.</h2>
          <p>Upload your CV once, apply to open roles, and track your CV screening, coding assessments, and HR interviews.</p>
          <div className="auth-pitch-points">
            <span>Reusable PDF CV library</span>
            <span>Real-time application stage tracking</span>
            <span>Direct links to assessments and HR interviews</span>
          </div>
        </div>
        <p className="auth-footnote">Hiring for your team? <a href="/recruiter/login">Open Recruiter Portal</a></p>
      </aside>
      <div className="auth-panel">
        <ThemeToggle />
        {checking ? (
          <p role="status">Checking session…</p>
        ) : currentUser && currentUser.role !== 'applicant' ? (
          <div className="portal-modal surface-card" role="dialog" aria-modal="true" aria-labelledby="cand-auth-switch-title">
            <p className="section-eyebrow">Session mismatch</p>
            <h2 id="cand-auth-switch-title">Recruiter account active</h2>
            <p>You are currently signed in as a recruiter ({currentUser.email}). Switch to a candidate account to apply.</p>
            <div className="portal-modal-actions">
              <button type="button" className="button button-primary" onClick={() => { void switchToCandidate(); }}>
                Switch to Candidate Account
              </button>
              <a className="button button-secondary" href="/recruiter">Go to Recruiter Portal</a>
            </div>
          </div>
        ) : (
          <AuthPage
            lockedRole="applicant"
            initialMode="login"
            onSuccess={() => {
              const next = new URLSearchParams(window.location.search).get('next') ?? '';
              const safeNext = next.startsWith('/jobs/') || next === '/candidate/applications' ? next : '';
              navigateTo(safeNext || '/applicants');
            }}
          />
        )}
      </div>
    </div>
  );
}

function RecruiterPortalGuard({ active, children }: { active: 'overview' | 'jobs' | 'new-job'; children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  const checkSession = useCallback(() => {
    setLoading(true);
    requestJson<AuthUser>('/api/auth/me')
      .then((account) => setUser(account))
      .catch(() => setUser(null))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    checkSession();
  }, [checkSession]);

  if (loading) {
    return (
      <RecruiterShell active={active}>
        <p role="status">Checking recruiter session…</p>
      </RecruiterShell>
    );
  }

  if (!user) {
    return <RecruiterAuthRoute onAuthenticated={checkSession} />;
  }

  if (user.role !== 'recruiter') {
    return (
      <div className="portal-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="recruiter-guard-switch">
        <div className="portal-modal surface-card">
          <p className="section-eyebrow">Recruiter portal</p>
          <h2 id="recruiter-guard-switch">Candidate account is signed in</h2>
          <p>You are currently signed in as {user.email} (candidate). Log out and sign in with your recruiter account to continue.</p>
          <div className="portal-modal-actions">
            <button
              type="button"
              className="button button-primary"
              onClick={() => {
                void fetch('/api/auth/logout', { method: 'POST', credentials: 'include' }).then(() => {
                  setUser(null);
                });
              }}
            >
              Switch to Recruiter Account
            </button>
            <a className="button button-secondary" href="/applicants">Go to Candidate Portal</a>
          </div>
        </div>
      </div>
    );
  }

  const companyDisplayName = (user.company_name || '').trim() || user.name;
  const companySubtitle = user.name && user.company_name && user.name !== user.company_name ? user.name : user.email;
  return <RecruiterShell active={active} profileName={companyDisplayName} profileSubtitle={companySubtitle}>{children}</RecruiterShell>;
}

type RecruiterProjectTab = 'dashboard' | 'screening' | 'coding' | 'coding-2' | 'hr-round' | 'rejected';

const recruiterProjectTabs: Array<{ id: RecruiterProjectTab; label: string; stage?: string }> = [
  { id: 'dashboard', label: 'Overview' },
  { id: 'screening', label: 'CV screening', stage: 'online_assessment' },
  { id: 'coding', label: 'Coding round 1', stage: 'coding_assessment' },
  { id: 'coding-2', label: 'Coding round 2', stage: 'coding_assessment_2' },
  { id: 'hr-round', label: 'HR round', stage: 'hr_round' },
  { id: 'rejected', label: 'Rejected' },
];

function RecruiterJobProject({ jobId, active, children }: { jobId: string; active: RecruiterProjectTab; children: ReactNode }) {
  const [job, setJob] = useState<{ id: string; title: string; status: string; stage_order?: string[] } | null>(null);
  const [apps, setApps] = useState<ApplicationDetails[] | null>(null);
  const [error, setError] = useState('');
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [removing, setRemoving] = useState(false);

  const loadCounts = useCallback(() => {
    requestJson<ApplicationDetails[]>(`/api/recruiter/jobs/${jobId}/applications`)
      .then((items) => {
        if (Array.isArray(items)) setApps(items);
      })
      .catch(() => undefined);
  }, [jobId]);

  useEffect(() => {
    requestJson<typeof job>(`/api/recruiter/jobs/${jobId}`).then(setJob).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load this job.'));
    loadCounts();
  }, [jobId, loadCounts]);

  useEffect(() => {
    const refresh = () => loadCounts();
    window.addEventListener('swifthire:applications-updated', refresh);
    return () => window.removeEventListener('swifthire:applications-updated', refresh);
  }, [loadCounts]);

  const isRejectedApp = (item: Pick<ApplicationDetails, 'status' | 'current_stage' | 'rejected_stage'>) =>
    item.status === 'rejected' || item.current_stage === 'rejected' || Boolean(item.rejected_stage);

  const tabCountFor = (tab: { id: RecruiterProjectTab; stage?: string }) => {
    if (!apps) return null;
    if (tab.id === 'rejected') return apps.filter(isRejectedApp).length;
    if (tab.id === 'dashboard') return apps.filter((item) => !isRejectedApp(item)).length;
    if (tab.stage) return apps.filter((item) => !isRejectedApp(item) && item.current_stage === tab.stage).length;
    return null;
  };

  const removeProject = async () => {
    setRemoving(true);
    setError('');
    try {
      await requestJson<void>(`/api/recruiter/jobs/${jobId}`, { method: 'DELETE' });
      navigateTo('/recruiter/jobs');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not remove this project.');
      setConfirmRemove(false);
    } finally {
      setRemoving(false);
    }
  };

  const currentTab = recruiterProjectTabs.find((tab) => tab.id === active);
  return <div className="job-project">
    <a className="back-link" href="/recruiter/jobs">All jobs</a>
    <header className="job-project-heading">
      <div>
        <p className="section-eyebrow">Job project</p>
        <h1>{job?.title ?? (error ? 'Job workspace' : 'Loading job...')}</h1>
        <p>{job ? `${job.status === 'published' ? 'Published role' : job.status} | ${job.stage_order?.length ?? 0} configured stages` : 'One workspace for every candidate and hiring stage.'}</p>
      </div>
      <div className="project-header-actions">
        <a className="button button-secondary button-small" href={`/recruiter/jobs/${jobId}/edit`}>Edit role</a>
        {confirmRemove ? (
          <>
            <button type="button" className="button button-danger button-small" disabled={removing} onClick={() => { void removeProject(); }}>
              {removing ? 'Removing...' : 'Confirm remove'}
            </button>
            <button type="button" className="button button-secondary button-small" disabled={removing} onClick={() => setConfirmRemove(false)}>
              Cancel
            </button>
          </>
        ) : (
          <button type="button" className="job-delete-action" onClick={() => setConfirmRemove(true)}>Remove project</button>
        )}
      </div>
    </header>
    <nav className="job-project-tabs" aria-label="Job project phases">{recruiterProjectTabs.map((tab) => {
      const count = tabCountFor(tab);
      return (
        <a key={tab.id} className={`${tab.id === active ? 'active' : ''} ${tab.id === 'rejected' ? 'job-project-tab-rejected' : ''}`.trim()} aria-current={tab.id === active ? 'page' : undefined} href={`/recruiter/jobs/${jobId}/${tab.id}`}>
          {tab.label}
          {count !== null ? <span className={`tab-count-badge${tab.id === 'rejected' ? ' tab-count-badge-rejected' : ''}`}>{count}</span> : null}
        </a>
      );
    })}</nav>
    {error ? <p role="alert" className="status-error">{error}</p> : null}
    {currentTab?.stage && !job?.stage_order?.includes(currentTab.stage) ? <p className="project-stage-notice">{currentTab.id === 'screening' ? 'CV screening is a required first phase for every job. Restart the backend to update existing jobs.' : <>This phase is not in the current job workflow. Add <code>{currentTab.stage}</code> to the stage order in Edit role to activate it.</>}</p> : null}
    {children}
  </div>;
}

function RecruiterJobsRoute() {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [creatingSample, setCreatingSample] = useState(false);
  const [deletingJobId, setDeletingJobId] = useState('');

  const loadJobs = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setJobs(await requestJson<JobSummary[]>('/api/recruiter/jobs'));
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Could not load recruiter jobs.');
    } finally {
      setLoading(false);
    }
  }, []);

  const createSampleJob = async () => {
    setCreatingSample(true);
    setError('');
    try {
      await requestJson('/api/recruiter/jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: 'Product Designer (SwiftHyre sample)',
          description: 'We are looking for a product designer to lead user research, product strategy, interaction design, prototyping, and cross-functional collaboration. Experience with Figma, usability testing, design systems, and accessible product interfaces is helpful.',
          status: 'published',
          stage_order: ['coding_assessment', 'coding_assessment_2', 'hr_round'],
          coding_assessment_url: 'https://example.com/external-coding-assessment',
          recommendation_threshold: 60,
        }),
      });
      await loadJobs();
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : 'Could not create the sample job.');
    } finally {
      setCreatingSample(false);
    }
  };

  const deleteJob = async (job: JobSummary) => {
    setDeletingJobId(job.id);
    setError('');
    try {
      await requestJson<void>(`/api/recruiter/jobs/${job.id}`, { method: 'DELETE' });
      setJobs((current) => current.filter((item) => item.id !== job.id));
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : 'Could not remove this project.');
    } finally {
      setDeletingJobId('');
    }
  };

  useEffect(() => {
    void loadJobs();
  }, [loadJobs]);

  return (
    <div className="app-shell">
      <div className="page-shell">
        <p><a href="/" className="secondary-button">SwiftHyre home</a></p>
        {loading ? <p role="status">Loading jobs...</p> : null}
        {error ? (
          <section>
            <p role="alert" className="status-error">{error}</p>
            <button type="button" className="primary-button" onClick={() => { void loadJobs(); }}>Retry</button>
          </section>
        ) : null}
        {!loading ? <JobListPage jobs={jobs} onCreateSample={() => { void createSampleJob(); }} creatingSample={creatingSample} onDelete={(job) => { void deleteJob(job); }} deletingJobId={deletingJobId} /> : null}
      </div>
    </div>
  );
}

function RecruiterOverviewRoute() {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [confirmRemoveId, setConfirmRemoveId] = useState('');
  const [removingId, setRemovingId] = useState('');
  useEffect(() => {
    requestJson<JobSummary[]>('/api/recruiter/jobs')
      .then(setJobs)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load your workspace.'))
      .finally(() => setLoading(false));
  }, []);
  const removeProject = async (jobId: string) => {
    setRemovingId(jobId);
    setError('');
    try {
      await requestJson<void>(`/api/recruiter/jobs/${jobId}`, { method: 'DELETE' });
      setJobs((current) => current.filter((item) => item.id !== jobId));
      setConfirmRemoveId('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not remove this project.');
    } finally {
      setRemovingId('');
    }
  };
  const openRoles = jobs.filter((job) => job.status === 'published').length;
  const drafts = jobs.filter((job) => job.status === 'draft').length;
  return (
    <div className="recruiter-overview page-view">
      <header className="recruiter-welcome">
        <div><p className="section-eyebrow">Recruiter portal</p><h1>Your hiring workspace</h1><p>Every role is its own project, with a dedicated dashboard and candidate pipeline.</p></div>
        <a href="/recruiter/jobs/new" className="button button-primary">Create a role</a>
      </header>
      {error ? <p role="alert" className="status-error">{error}</p> : null}
      <section className="recruiter-stat-grid" aria-label="Workspace summary">
        <article><span>All roles</span><strong>{loading ? '...' : jobs.length}</strong><small>Job projects in your workspace</small></article>
        <article><span>Published</span><strong>{loading ? '...' : openRoles}</strong><small>Accepting applicants</small></article>
        <article><span>Drafts</span><strong>{loading ? '...' : drafts}</strong><small>Not published yet</small></article>
      </section>
      <section className="recruiter-overview-grid">
        <div className="jobs-panel">
          <div className="panel-heading"><div><h2>Your job projects</h2><p>Open a role to manage its hiring process</p></div><a href="/recruiter/jobs">All jobs</a></div>
          {loading ? <p className="overview-message">Loading your roles...</p> : jobs.length ? <ul className="job-list">{jobs.slice(0, 5).map((job) => <li className="job-card" key={job.id}><div className="job-card-main"><div className="job-title-line"><h3>{job.title}</h3><span className={`status-pill status-${job.status}`}>{job.status}</span></div><p>Dedicated dashboard and hiring phases</p></div><div className="job-card-actions"><a className="button button-secondary button-small" href={`/recruiter/jobs/${job.id}/dashboard`}>Open project</a>{confirmRemoveId === job.id ? <><button type="button" className="button button-danger button-small" disabled={removingId === job.id} onClick={() => { void removeProject(job.id); }}>{removingId === job.id ? 'Removing...' : 'Confirm remove'}</button><button type="button" className="button button-secondary button-small" disabled={removingId === job.id} onClick={() => setConfirmRemoveId('')}>Cancel</button></> : <button type="button" className="job-delete-action" onClick={() => setConfirmRemoveId(job.id)}>Remove project</button>}</div></li>)}</ul> : <div className="overview-message"><h3>Create your first job project</h3><p>Set up a role, publish its application page, and manage every candidate from its project dashboard.</p><a className="button button-primary button-small" href="/recruiter/jobs/new">Create a role</a></div>}
        </div>
        <aside className="recruiter-quickstart"><p className="section-eyebrow">Getting started</p><h2>One workspace for each role.</h2><p>Each project brings together CV screening, PlayLogix coding rounds, HR interviews, and recruiter decisions.</p><a href="/recruiter/jobs/new">Create a job</a><a href="/recruiter/jobs">Manage all jobs</a></aside>
      </section>
    </div>
  );
}

function ApplicantsPortalRoute() {
  return <ApplicantPortal />;
}

function CreateJobRoute() {
  return <div className="page-view"><a className="back-link" href="/recruiter/jobs">Back to jobs</a><header className="page-heading"><div><p className="section-eyebrow">Recruiting workspace</p><h1>Create a job</h1><p className="page-description">Publish a role and set its match threshold, coding link, and interview stages.</p></div></header><section className="editor-card"><JobEditor onSave={async (job) => { await requestJson('/api/recruiter/jobs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(job) }); navigateTo('/recruiter/jobs'); }} /></section></div>;
}

function EditJobRoute({ jobId }: { jobId: string }) {
  const [job, setJob] = useState<EditableJob & { id: string } | null>(null);
  const [error, setError] = useState('');
  useEffect(() => { requestJson<EditableJob & { id: string }>(`/api/recruiter/jobs/${jobId}`).then(setJob).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load this job.')); }, [jobId]);
  return <div className="page-view"><a className="back-link" href="/recruiter/jobs">Back to jobs</a><header className="page-heading"><div><p className="section-eyebrow">Recruiting workspace</p><h1>Edit job</h1><p className="page-description">Update the job description, pass threshold, and stage settings.</p></div></header>{error ? <p role="alert" className="status-error">{error}</p> : null}{job ? <section className="editor-card"><JobEditor key={job.id} initialJob={job} onSave={async (updates) => { await requestJson(`/api/recruiter/jobs/${jobId}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(updates) }); navigateTo('/recruiter/jobs'); }} /></section> : !error ? <p role="status">Loading job…</p> : null}</div>;
}

function LandingRoute() {
  return (
    <main className="home-page">
      <header className="home-nav">
        <a className="home-brand" href="/"><span className="home-brand-mark"><BrandMark size={34} /></span><span>swift<span>hyre</span></span></a>
        <span className="home-nav-caption">Recruiting teams &amp; candidates, separated cleanly.</span>
      </header>
      <section className="home-hero">
        <div className="home-orbit home-orbit-one" /><div className="home-orbit home-orbit-two" />
        <div className="home-hero-copy">
          <p className="home-kicker"><span /> BUILT FOR BOTH SIDES OF HIRING</p>
          <h1>Better hiring,<br /><em>for everyone.</em></h1>
          <p className="home-intro">A focused workspace for hiring teams, and one calm place for candidates to apply, track progress, and keep documents ready.</p>
        </div>
        <div className="portal-choices">
          <article className="portal-choice portal-choice-recruiter">
            <div className="portal-choice-top"><span className="portal-icon">R</span><span className="portal-index">FOR HIRING TEAMS</span></div>
            <h2>Recruiter Portal</h2>
            <p>Build a role-specific pipeline, review CV matches, coordinate assessments, and move decisions forward.</p>
            <div className="portal-cta-row">
              <a className="portal-cta portal-cta-dark" href="/recruiter">Open Recruiter Portal <span aria-hidden="true">→</span></a>
              <a className="portal-sublink" href="/recruiter/login">Recruiter sign in</a>
            </div>
          </article>
          <article className="portal-choice portal-choice-applicant">
            <div className="portal-choice-top"><span className="portal-icon">A</span><span className="portal-index">FOR CANDIDATES</span></div>
            <h2>Candidate Portal</h2>
            <p>Keep your CV ready, apply to open roles, and follow each application through the hiring process.</p>
            <div className="portal-cta-row">
              <a className="portal-cta portal-cta-light" href="/applicants">Open Candidate Portal <span aria-hidden="true">→</span></a>
              <a className="portal-sublink" href="/applicants/login">Candidate sign in</a>
            </div>
          </article>
        </div>
        <div className="home-highlights" aria-label="SwiftHyre highlights">
          <div><span>01</span><p><strong>One workspace per role</strong><small>Recruiters keep every pipeline organized.</small></p></div>
          <div><span>02</span><p><strong>One profile to reuse</strong><small>Candidates keep documents ready to apply.</small></p></div>
          <div><span>03</span><p><strong>Clear next steps</strong><small>Both sides can follow the process.</small></p></div>
        </div>
      </section>
      <footer className="home-footer"><span>SwiftHyre</span><span>Recruiter &amp; Candidate workspaces</span><span>2026</span></footer>
    </main>
  );
}

function PublicJobRoute({ slug }: { slug: string }) {
  const [job, setJob] = useState<JobDetails | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    requestJson<JobDetails>(`/api/public/jobs/${encodeURIComponent(slug)}`).then(setJob).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load this job.'));
    requestJson<AuthUser>('/api/auth/me').then(setUser).catch(() => setUser(null));
  }, [slug]);
  return <div className="app-shell"><main className="page-shell surface-card public-job-card">{error ? <p role="alert" className="status-error">{error}</p> : null}{job ? <><p className="landing-eyebrow">Open position</p><PublicJobPage job={job} /><section className="application-section"><h2>Apply for this role</h2><p>Applications require a verified candidate account so you can track every stage.</p>{user?.role === 'applicant' && user.email_verified ? <ApplicationForm jobSlug={slug} /> : <a className="button button-primary" href={`/applicants/login?next=${encodeURIComponent(window.location.pathname)}`}>{user ? 'Switch to a candidate account' : 'Sign in or create a candidate account to apply'}</a>}</section></> : <p role="status">Loading job...</p>}</main></div>;
}

function CandidateApplicationsRoute() {
  const [items, setItems] = useState<Array<{ id: string; job_id: string; public_slug: string; job_title: string; status: string; current_stage: string; created_at: string }>>([]);
  const [error, setError] = useState('');
  useEffect(() => { requestJson<typeof items>('/api/applicant/applications').then(setItems).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Sign in with a verified candidate account.')); }, []);
  return <div className="page-shell page-view"><header className="page-heading"><div><p className="section-eyebrow">Candidate portal</p><h1>My applications</h1><p className="page-description">Track your applications and next steps.</p></div></header>{error ? <section className="empty-state"><p role="alert">{error}</p><a className="button button-primary" href="/applicants/login">Sign in</a></section> : items.length ? <section className="jobs-panel"><ul className="job-list">{items.map((item) => <li className="job-card" key={item.id}><div className="job-card-main"><h3>{item.job_title}</h3><p>{item.status.replace(/_/g, ' ')} · {item.current_stage.replace(/_/g, ' ')}</p></div><a href={`/jobs/${item.public_slug}`}>View role</a></li>)}</ul></section> : <section className="empty-state"><span className="empty-state-mark">A</span><h2>No applications yet</h2><p>Explore job links shared by recruiters and apply with your verified account.</p><a href="/applicants" className="button button-secondary">Browse open roles</a></section>}</div>;
}

function RecruiterApplicationsRoute({ jobId, stageFilter, rejectedOnly = false }: { jobId: string; stageFilter?: string; rejectedOnly?: boolean }) {
  const [applications, setApplications] = useState<ApplicationDetails[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => requestJson<ApplicationDetails[]>(`/api/recruiter/jobs/${jobId}/applications`).then((items) => setApplications(Array.isArray(items) ? items : [])).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load applications.')), [jobId]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!applications.some((application) => ['queued', 'processing'].includes(application.screening?.status ?? ''))) return;
    const timer = window.setInterval(() => { void load(); }, 2500);
    return () => window.clearInterval(timer);
  }, [applications, load]);
  const extractAll = async () => { setBusy(true); setError(''); try { const result = await requestJson<{ extracted: number; failed: number }>(`/api/recruiter/jobs/${jobId}/applications/extract`, { method: 'POST' }); await load(); setError(`Extracted text from ${result.extracted} CV(s). ${result.failed ? `${result.failed} need manual review; open each candidate to see why.` : 'Review a candidate to inspect the extracted text, then run AI screening.'}`); } catch (e) { setError(e instanceof Error ? e.message : 'CV extraction failed.'); } finally { setBusy(false); } };
  const screenAll = async () => { setBusy(true); setError(''); try { const result = await requestJson<{ queued: number }>(`/api/recruiter/jobs/${jobId}/applications/screen`, { method: 'POST' }); await load(); setError(`Queued ${result.queued} CV(s) for AI screening. Results will appear here when the worker finishes.`); } catch (e) { setError(e instanceof Error ? e.message : 'CV screening could not be queued.'); } finally { setBusy(false); } };
  const isRejectedApp = (application: Pick<ApplicationDetails, 'status' | 'current_stage' | 'rejected_stage'>) =>
    application.status === 'rejected' || application.current_stage === 'rejected' || Boolean(application.rejected_stage);
  const rejectedCount = applications.filter(isRejectedApp).length;
  const visibleApplications = rejectedOnly
    ? applications.filter(isRejectedApp)
    : stageFilter
      ? applications.filter((application) => application.current_stage === stageFilter && !isRejectedApp(application))
      : applications.filter((application) => !isRejectedApp(application));
  const phaseLabel = rejectedOnly ? 'Rejected candidates' : recruiterProjectTabs.find((tab) => tab.stage === stageFilter)?.label ?? 'Applicants';
  const allExtracted = visibleApplications.length > 0 && visibleApplications.every((application) => application.resume_extraction_status === 'ready');
  return <div className="page-view project-phase"><header className="page-heading"><div><p className="section-eyebrow">{rejectedOnly ? 'Finalized' : 'Hiring phase'}</p><h2>{phaseLabel}</h2><p className="page-description">{rejectedOnly ? 'Candidates rejected from any hiring stage appear here with their automatic rejection email status.' : 'Review active candidates in this phase and move qualified applicants forward.'}</p></div>{!rejectedOnly && stageFilter === 'online_assessment' ? <div className="phase-actions"><button type="button" className="button button-secondary" disabled={busy || !visibleApplications.length} onClick={() => void extractAll()}>{busy ? 'Working...' : 'Extract CV data'}</button><button type="button" className="button button-primary" disabled={busy || !allExtracted} onClick={() => void screenAll()}>{busy ? 'Working...' : 'Run AI screening'}</button></div> : null}</header>{error ? <p role="status">{error}</p> : null}{visibleApplications.length === 0 ? <section className="empty-state"><h2>{rejectedOnly ? 'No rejected candidates' : applications.length ? 'No active candidates in this phase' : 'No applicants yet'}</h2><p>{rejectedOnly ? 'Candidates rejected during screening, coding, interview, or HR rounds will move here automatically.' : applications.length ? 'Active candidates in this stage will appear here. Rejected candidates are in the Rejected tab.' : 'Applications for this role will appear here when candidates apply.'}</p></section> : <section className="jobs-panel"><div className="panel-heading"><div><h2>{visibleApplications.length} {rejectedOnly ? 'rejected' : 'active'} {visibleApplications.length === 1 ? 'candidate' : 'candidates'}</h2><p>{rejectedOnly ? 'Automatic rejection email statuses are shown below for each candidate.' : 'Extract PDF text first; inspect it on the candidate page before starting AI screening.'}</p></div>{!rejectedOnly && rejectedCount > 0 ? <a className="toolbar-rejected-link" href={`/recruiter/jobs/${jobId}/rejected`}>{rejectedCount} Rejected</a> : null}</div><ul className="job-list">{visibleApplications.map((application) => {
    const isRejected = application.status === 'rejected';
    return <li className={`job-card${isRejected ? ' job-card-rejected' : ''}`} key={application.id}><div className="job-card-main"><div className="job-title-line"><h3>{application.applicant_name}</h3><span className={`status-pill${isRejected ? ' status-rejected' : ''}`}>{isRejected ? 'Rejected' : application.status.replace(/_/g, ' ')}</span></div><p>{application.email} | {isRejected ? `Rejected at ${(application.rejected_stage ?? application.current_stage).replace(/_/g, ' ')} | ${application.rejection_email_status === 'sent' ? 'Rejection email sent' : application.rejection_email_status === 'failed' ? 'Rejection email failed' : 'Rejection recorded'}` : `${application.resume_extraction_status === 'ready' ? 'PDF text extracted' : application.resume_extraction_status === 'failed' ? 'PDF extraction failed' : 'PDF not extracted'} | ${application.screening?.status === 'queued' || application.screening?.status === 'processing' ? 'AI screening queued' : application.screening?.status === 'screening_failed' ? 'AI screening failed; retry from this phase' : application.screening?.score == null ? 'CV not screened' : `CV match ${application.screening.score}%`}`}</p></div><a className="button button-secondary button-small" href={`/recruiter/jobs/${jobId}/applications/${application.id}`}>Open candidate</a></li>;
  })}</ul></section>}</div>;
}

function ApplicationDetailRoute({ jobId, applicationId }: { jobId: string; applicationId: string }) {
  const [application, setApplication] = useState<ApplicationDetails | null>(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [emailBusy, setEmailBusy] = useState(false);
  const [decisionBusy, setDecisionBusy] = useState<'advance' | 'reject' | null>(null);
  const [rejectEmailBusy, setRejectEmailBusy] = useState(false);
  const [acceptEmailBusy, setAcceptEmailBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setApplication(await requestJson<ApplicationDetails>(`/api/recruiter/jobs/${jobId}/applications/${applicationId}`));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load this application.');
    }
  }, [jobId, applicationId]);
  useEffect(() => { void load(); }, [load]);

  const act = async (decision: 'advance' | 'reject') => {
    if (!application) return;
    setDecisionBusy(decision);
    setError('');
    setMessage('');
    try {
      const result = await requestJson<{
        decision: string;
        application_status?: string;
        rejection_email_status?: string | null;
        rejection_email_error?: string | null;
        acceptance_email_status?: string | null;
        acceptance_email_error?: string | null;
      }>(`/api/recruiter/jobs/${jobId}/applications/${applicationId}/decisions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          decision,
          expected_stage: application.current_stage,
          idempotency_key: `${application.id}-${application.current_stage}-${decision}-${Date.now()}`,
        }),
      });
      await load();
      window.dispatchEvent(new CustomEvent('swifthire:applications-updated'));
      if (decision === 'advance') {
        if (result.application_status === 'accepted' && result.acceptance_email_status === 'sent') setMessage('Candidate selected. Acceptance email sent automatically.');
        else if (result.application_status === 'accepted' && result.acceptance_email_status === 'failed') {
          setMessage('Candidate selected.');
          setError(`Acceptance email failed: ${result.acceptance_email_error || 'email provider error'}. You can retry below.`);
        } else if (result.application_status === 'accepted') setMessage('Candidate selected.');
        else setMessage('Candidate moved to the next round.');
      } else if (result.rejection_email_status === 'sent') {
        setMessage('Candidate rejected. Rejection email sent automatically.');
      } else if (result.rejection_email_status === 'failed') {
        setMessage('Candidate rejected and moved to the rejected list.');
        setError(`Rejection email failed: ${result.rejection_email_error || 'email provider error'}. You can retry below.`);
      } else {
        setMessage('Candidate rejected and moved to the rejected list.');
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not update this application.');
    } finally {
      setDecisionBusy(null);
    }
  };

  const retryRejectionEmail = async () => {
    setRejectEmailBusy(true);
    setError('');
    setMessage('');
    try {
      const result = await requestJson<{ status: string; error?: string | null }>(`/api/recruiter/jobs/${jobId}/applications/${applicationId}/rejection-email`, { method: 'POST' });
      if (result.status !== 'sent') throw new Error(result.error || 'Rejection email could not be sent.');
      setMessage('Rejection email sent to candidate.');
      await load();
      window.dispatchEvent(new CustomEvent('swifthire:applications-updated'));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not send rejection email.');
    } finally {
      setRejectEmailBusy(false);
    }
  };

  const retryAcceptanceEmail = async () => {
    setAcceptEmailBusy(true); setError(''); setMessage('');
    try {
      const result = await requestJson<{ status: string; error?: string | null }>(`/api/recruiter/jobs/${jobId}/applications/${applicationId}/acceptance-email`, { method: 'POST' });
      if (result.status !== 'sent') throw new Error(result.error || 'Acceptance email could not be sent.');
      setMessage('Acceptance email sent to candidate.');
      await load();
      window.dispatchEvent(new CustomEvent('swifthire:applications-updated'));
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not send acceptance email.'); }
    finally { setAcceptEmailBusy(false); }
  };

  const sendEligibilityEmail = async () => {
    setEmailBusy(true); setError(''); setMessage('');
    try {
      const result = await requestJson<{ status: string; error?: string }>(`/api/recruiter/jobs/${jobId}/applications/${applicationId}/eligibility-email`, { method: 'POST' });
      if (result.status !== 'sent') throw new Error(result.error || 'Eligibility email could not be sent.');
      setMessage('Eligibility email sent to candidate.');
      await load();
      window.dispatchEvent(new CustomEvent('swifthire:applications-updated'));
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not send eligibility email.'); }
    finally { setEmailBusy(false); }
  };

  const isRejected = application ? (application.status === 'rejected' || application.current_stage === 'rejected' || Boolean(application.rejected_stage)) : false;
  const isFinalized = isRejected || application?.status === 'accepted';
  const threshold = application?.screening_threshold ?? 75;
  const codingThreshold = application?.recommendation_threshold ?? 60;
  const getCodingResult = (stage: string) =>
    application?.external_coding_results?.[stage] ??
    (stage === 'coding_assessment' ? application?.external_coding_result : null) ??
    null;
  const round1CodingResult = getCodingResult('coding_assessment');
  const round2CodingResult = getCodingResult('coding_assessment_2');
  const canAdvance = !isFinalized;
  const advanceLabel = application?.current_stage === 'online_assessment'
    ? 'Advance to coding round 1'
    : 'Move candidate to next round';

  return <div className="page-view"><a className="back-link" href={isRejected ? `/recruiter/jobs/${jobId}/rejected` : `/recruiter/jobs/${jobId}/screening`}>{isRejected ? 'Back to Rejected list' : 'Back to CV screening'}</a>{application ? <>
    <header className="page-heading"><div><p className="section-eyebrow">Candidate review</p><h1>{application.applicant_name}</h1><p className="page-description">{application.email} | {isRejected ? <span className="status-pill status-rejected">Rejected</span> : application.status.replace(/_/g, ' ')}</p></div><a className="button button-secondary" href={`/api/recruiter/jobs/${jobId}/applications/${applicationId}/cv`}>Download CV</a></header>
    {!isFinalized && application.current_stage === 'hr_round' ? <HRRoundPanel jobId={jobId} applicationId={applicationId} /> : null}
    <div className="detail-grid"><ApplicationReviewPage application={application} /><section className={`application-stage-panel${isRejected ? ' candidate-card-rejected' : ''}`}><h2>Hiring stage</h2><p>Current stage: <strong>{(isRejected ? application.rejected_stage ?? application.current_stage : application.current_stage).replace(/_/g, ' ')}</strong></p><p>CV screening threshold: <strong>{threshold}%</strong> | Stage pass threshold: <strong>{codingThreshold}%</strong></p>
      {isRejected ? (
        <div className="status-error">
          <strong>Candidate rejected</strong> — moved to the <a href={`/recruiter/jobs/${jobId}/rejected`}>Rejected list</a>.
          <p>{application.rejection_email_status === 'sent' ? `Rejection email sent automatically to ${application.email}.` : application.rejection_email_status === 'failed' ? `Rejection email failed: ${application.rejection_email_error || 'email provider error'}.` : 'Rejection email queued or not sent.'}</p>
          {application.rejection_email_status === 'failed' ? (
            <button type="button" className="button button-secondary button-small" disabled={rejectEmailBusy} onClick={() => { void retryRejectionEmail(); }}>
              {rejectEmailBusy ? 'Sending…' : 'Retry rejection email'}
            </button>
          ) : null}
        </div>
      ) : null}
      {application.status === 'accepted' ? <div className={application.acceptance_email_status === 'failed' ? 'status-error' : 'result-summary'}>
        <strong>Candidate selected</strong>
        <p>{application.acceptance_email_status === 'sent' ? `Acceptance email sent to ${application.email}.` : application.acceptance_email_status === 'failed' ? `Acceptance email failed: ${application.acceptance_email_error || 'email provider error'}.` : 'Acceptance email was not sent.'}</p>
        {application.acceptance_email_status !== 'sent' ? <button type="button" className="button button-secondary button-small" disabled={acceptEmailBusy} onClick={() => void retryAcceptanceEmail()}>{acceptEmailBusy ? 'Sending…' : 'Send or retry acceptance email'}</button> : null}
      </div> : null}
      {!isFinalized && application.current_stage === 'online_assessment' && application.screening?.status === 'ok' && !application.screening.eligible ? <p className="status-error">CV match is below {threshold}%. Recruiter review can still move this candidate forward.</p> : null}
      {!isFinalized && application.current_stage === 'online_assessment' && application.screening?.status === 'ok' && application.screening.eligible ? (
        application.eligibility_email_status === 'sent' ? (
          <p role="status">Eligibility email sent to candidate.</p>
        ) : (
          <button type="button" className="button button-secondary" disabled={emailBusy} onClick={() => void sendEligibilityEmail()}>
            {emailBusy ? 'Sending…' : application.eligibility_email_status === 'failed' ? 'Retry eligibility email' : 'Send eligibility email'}
          </button>
        )
      ) : null}
      {!isFinalized && application.current_stage === 'online_assessment' && !application.screening?.status?.includes('failed') && application.screening?.status !== 'ok' ? <p>CV screening is pending. Recruiter review can still move this candidate forward.</p> : null}
      {!isFinalized && application.current_stage.startsWith('coding_assessment') ? <CodingAssessmentConfigPanel key={`${application.id}-${application.current_stage}`} jobId={jobId} applicationId={applicationId} playlogixAssessment={application.playlogix_assessment} onUpdated={load} /> : null}
      {round1CodingResult ? <p>Coding round 1 score: <strong>{round1CodingResult.score}%</strong> {round1CodingResult.score >= codingThreshold ? '— Eligible for next round' : `— Below ${codingThreshold}% threshold`}</p> : null}
      {round2CodingResult ? <p>Coding round 2 score: <strong>{round2CodingResult.score}%</strong> {round2CodingResult.score >= codingThreshold ? '— Eligible for next round' : `— Below ${codingThreshold}% threshold`}</p> : null}
      {error ? <p role="alert" className="status-error">{error}</p> : null}
      {message ? <p role="status">{message}</p> : null}
      {!isFinalized ? (
        <div className="stage-actions">
          {canAdvance ? <button type="button" className="button button-primary" disabled={decisionBusy !== null} onClick={() => { void act('advance'); }}>{decisionBusy === 'advance' ? 'Moving…' : advanceLabel}</button> : null}
          <button type="button" className="button button-danger" disabled={decisionBusy !== null} onClick={() => { void act('reject'); }}>{decisionBusy === 'reject' ? 'Rejecting…' : 'Reject'}</button>
        </div>
      ) : null}
    </section></div>
    <section className="jobs-panel extracted-resume-panel"><div className="panel-heading"><div><h2>Extracted CV text</h2><p>{application.resume_extraction_status === 'ready' ? 'Text extracted from the uploaded PDF. Review it before AI screening.' : application.resume_extraction_status === 'failed' ? `Extraction failed: ${application.resume_extraction_error || 'the PDF could not be read.'}` : 'Extract this CV from the hiring phase page before running AI screening.'}</p></div></div>{application.resume_extracted_text ? <details><summary>View extracted text</summary><pre>{application.resume_extracted_text}</pre></details> : null}</section>
  </> : <>{error ? <p role="alert" className="status-error">{error}</p> : <p role="status">Loading candidate...</p>}</>}</div>;
}

function CandidateChallengeRoute({ jobSlug }: { jobSlug: string }) {
  const [challenges, setChallenges] = useState<PublicChallenge[]>([]);
  const [selectedChallengeId, setSelectedChallengeId] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [submissionMessage, setSubmissionMessage] = useState('');
  const challenge = challenges.find((item) => item.id === selectedChallengeId);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError('');

    requestJson<PublicChallenge[]>(`/api/public/jobs/${jobSlug}/coding-challenges`)
      .then((items) => {
        if (active) {
          setChallenges(items);
          setSelectedChallengeId(items[0]?.id ?? '');
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setLoadError(error instanceof Error ? error.message : 'Could not load coding challenges.');
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [jobSlug]);

  return (
    <div className="app-shell">
      <div className="page-shell">
        <main className="surface-card p-6 sm:p-8">
          <h1>SwiftHyre</h1>
          <h2>Coding challenges</h2>
          {loading ? <p role="status">Loading coding challenges...</p> : null}
          {loadError ? <p role="alert" className="status-error">{loadError}</p> : null}
          {!loading && !loadError && challenges.length === 0
            ? <p>No coding challenges are available for this job.</p>
            : null}
          {challenges.length > 1 ? (
            <label htmlFor="coding-challenge" className="mt-4 block text-sm text-[#A6AFBB]">
              Challenge
              <select
                id="coding-challenge"
                className="form-field"
                value={selectedChallengeId}
                onChange={(event) => setSelectedChallengeId(event.target.value)}
              >
                {challenges.map((item) => (
                  <option key={item.id} value={item.id}>{item.title}</option>
                ))}
              </select>
            </label>
          ) : null}
          {challenge ? (
            <CandidateCodingPage
              challenge={challenge}
              assessmentToken={new URLSearchParams(window.location.search).get('token') ?? ''}
              onSubmit={async (submission) => {
                const result = await requestJson<SubmissionResponse>(
                  `/api/public/coding-challenges/${submission.challengeId}/submissions`,
                  {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                      assessment_token: submission.assessmentToken,
                      language: submission.language,
                      source: submission.source,
                    }),
                  },
                );
                setSubmissionMessage(result.message ?? (
                  result.score === undefined
                    ? `Submission status: ${result.status}.`
                    : `Submission status: ${result.status}. Score: ${result.score}%.`
                ));
              }}
            />
          ) : null}
          {submissionMessage ? <p role="status">{submissionMessage}</p> : null}
        </main>
      </div>
    </div>
  );
}

function decodeRouteToken(token: string) {
  try {
    return decodeURIComponent(token);
  } catch {
    return token;
  }
}

function AppContent() {
  const [pathname, setPathname] = useState(window.location.pathname);
  useEffect(() => {
    const syncPathname = () => setPathname(window.location.pathname);
    window.addEventListener('popstate', syncPathname);
    return () => window.removeEventListener('popstate', syncPathname);
  }, []);

  if (pathname === '/recruiter/login') return <RecruiterAuthRoute />;
  if (pathname === '/applicants/login') return <CandidateAuthRoute />;
  if (pathname === '/auth/reset-password') {
    const role = new URLSearchParams(window.location.search).get('role');
    return <AuthPage lockedRole={role === 'applicant' ? 'applicant' : 'recruiter'} initialMode="login" />;
  }
  if (pathname === '/auth' || pathname === '/auth/verify') {
    const requestedRole = new URLSearchParams(window.location.search).get('role');
    return requestedRole === 'applicant' ? <CandidateAuthRoute /> : <RecruiterAuthRoute />;
  }

  if (pathname === '/recruiter/jobs/new') return <RecruiterPortalGuard active="new-job"><CreateJobRoute /></RecruiterPortalGuard>;
  if (pathname === '/recruiter' || pathname === '/recruiter/') return <RecruiterPortalGuard active="overview"><RecruiterOverviewRoute /></RecruiterPortalGuard>;
  if (pathname === '/applicants' || pathname === '/applicants/') return <CandidateShell><ApplicantsPortalRoute /></CandidateShell>;
  const editJob = pathname.match(/^\/recruiter\/jobs\/([^/]+)\/edit\/?$/);
  if (editJob) return <RecruiterPortalGuard active="jobs"><EditJobRoute jobId={editJob[1]} /></RecruiterPortalGuard>;
  const publicJob = pathname.match(/^\/jobs\/([^/]+)\/?$/);
  if (publicJob) return <CandidateShell><PublicJobRoute slug={decodeRouteToken(publicJob[1])} /></CandidateShell>;
  const applicationDetail = pathname.match(/^\/recruiter\/jobs\/([^/]+)\/applications\/([^/]+)\/?$/);
  if (applicationDetail) return <RecruiterPortalGuard active="jobs"><ApplicationDetailRoute jobId={applicationDetail[1]} applicationId={applicationDetail[2]} /></RecruiterPortalGuard>;
  const applicationsList = pathname.match(/^\/recruiter\/jobs\/([^/]+)\/applications\/?$/);
  if (applicationsList) return <RecruiterPortalGuard active="jobs"><RecruiterJobProject jobId={applicationsList[1]} active="screening"><RecruiterApplicationsRoute jobId={applicationsList[1]} stageFilter="online_assessment" /></RecruiterJobProject></RecruiterPortalGuard>;
  if (pathname === '/dev/email-outbox') return <CandidateShell><DevEmailOutboxPage /></CandidateShell>;

  if (pathname === '/recruiter/jobs' || pathname === '/recruiter/jobs/') {
    return <RecruiterPortalGuard active="jobs"><RecruiterJobsRoute /></RecruiterPortalGuard>;
  }

  const projectRoute = pathname.match(/^\/recruiter\/jobs\/([^/]+)\/(dashboard|results|screening|coding|coding-2|hr-round|rejected)\/?$/);
  if (projectRoute) {
    const jobId = projectRoute[1];
    const tab = projectRoute[2] === 'results' ? 'dashboard' : projectRoute[2] as RecruiterProjectTab;
    const stageFilter = recruiterProjectTabs.find((item) => item.id === tab)?.stage;
    const content = tab === 'dashboard'
      ? <RecruiterDashboardPage jobId={jobId} />
      : tab === 'rejected'
        ? <RecruiterApplicationsRoute jobId={jobId} rejectedOnly />
        : <RecruiterApplicationsRoute jobId={jobId} stageFilter={stageFilter} />;
    return <RecruiterPortalGuard active="jobs"><RecruiterJobProject jobId={jobId} active={tab}>{content}</RecruiterJobProject></RecruiterPortalGuard>;
  }

  const recruiterRoute = pathname.match(
    /^\/recruiter\/jobs\/([^/]+)\/coding-challenges\/?$/,
  );
  if (recruiterRoute) {
    return <RecruiterPortalGuard active="jobs"><RecruiterChallengeRoute jobId={recruiterRoute[1]} /></RecruiterPortalGuard>;
  }

  const assessmentRoute = pathname.match(/^\/assessments\/([^/]+)\/?$/);
  if (assessmentRoute) {
    return <CandidateShell><AssessmentRoutePage token={decodeRouteToken(assessmentRoute[1])} /></CandidateShell>;
  }

  const hrInterviewRoute = pathname.match(/^\/hr-interviews\/([^/]+)\/?$/);
  if (hrInterviewRoute) return <CandidateShell><CandidateVoiceInterviewPage token={decodeRouteToken(hrInterviewRoute[1])} /></CandidateShell>;

  if (pathname === '/candidate/applications' || pathname === '/candidate/applications/') return <CandidateShell><CandidateApplicationsRoute /></CandidateShell>;

  const candidateRoute = pathname.match(/^\/jobs\/([^/]+)\/coding-challenges\/?$/);
  if (candidateRoute) {
    return <CandidateShell><CandidateChallengeRoute jobSlug={candidateRoute[1]} /></CandidateShell>;
  }

  return <LandingRoute />;
}

export default function App() {
  return <Suspense fallback={<main className="page-shell"><p role="status">Loading SwiftHyre...</p></main>}><AppContent /></Suspense>;
}
