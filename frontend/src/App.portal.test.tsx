import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { vi } from 'vitest';
import App from './App';

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
  } as Response;
}

describe('Portal isolation, eligibility email, and 60% coding advance', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState({}, '', '/');
  });

  it('shows dedicated recruiter login gate on /recruiter when unauthenticated without redirecting home', async () => {
    window.history.pushState({}, '', '/recruiter');
    vi.spyOn(window, 'fetch').mockResolvedValueOnce(jsonResponse({ error: 'authentication required' }, 401));

    render(<App />);

    expect(await screen.findByRole('heading', { name: /recruiter sign in/i })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/recruiter');
    expect(screen.queryByText(/^authentication required$/i)).not.toBeInTheDocument();
  });

  it('shows session switch modal when a candidate opens /recruiter', async () => {
    window.history.pushState({}, '', '/recruiter');
    vi.spyOn(window, 'fetch').mockResolvedValueOnce(
      jsonResponse({ id: 'u1', name: 'Cand', email: 'cand@example.com', role: 'applicant', email_verified: true }),
    );

    render(<App />);

    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /switch to recruiter account/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /go to candidate portal/i })).toHaveAttribute('href', '/applicants');
  });

  it('shows Send eligibility email button after passing CV screening and posts to eligibility-email', async () => {
    window.history.pushState({}, '', '/recruiter/jobs/job-1/applications/app-1');
    const appData = {
      id: 'app-1',
      applicant_name: 'Ada Lovelace',
      email: 'ada@example.com',
      status: 'screening_eligible',
      current_stage: 'online_assessment',
      screening: {
        score: 88,
        eligible: true,
        criteria: [],
        summary: 'Strong fit',
        status: 'ok',
        method: 'model',
      },
      eligibility_email_status: null,
      recommendation_threshold: 60,
      screening_threshold: 75,
    };

    const fetchMock = vi.spyOn(window, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ id: 'r1', name: 'Rec', email: 'rec@example.com', role: 'recruiter', email_verified: true }))
      .mockResolvedValueOnce(jsonResponse(appData))
      .mockResolvedValueOnce(jsonResponse({ status: 'sent', error: null, eligibility_email_status: 'sent' }))
      .mockResolvedValueOnce(jsonResponse({ ...appData, eligibility_email_status: 'sent' }));

    render(<App />);

    const eligBtn = await screen.findByRole('button', { name: /send eligibility email/i });
    fireEvent.click(eligBtn);

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/recruiter/jobs/job-1/applications/app-1/eligibility-email',
        expect.objectContaining({ method: 'POST' }),
      );
    });
    expect((await screen.findAllByText(/eligibility email sent/i)).length).toBeGreaterThanOrEqual(1);
  });

  it('auto-syncs Playlogix coding result at 60% and shows Move candidate to next round button without brief/notes forms', async () => {
    window.history.pushState({}, '', '/recruiter/jobs/job-1/applications/app-1');
    const initialApp = {
      id: 'app-1',
      applicant_name: 'Ada Lovelace',
      email: 'ada@example.com',
      status: 'shortlisted',
      current_stage: 'coding_assessment',
      shortlist_email_status: 'sent',
      recommendation_threshold: 60,
      screening_threshold: 75,
      playlogix_assessment: {
        provider_assessment_id: 'plx-60',
        assessment_link: 'https://play-logix.vercel.app/assessment/plx-60',
        difficulty_level: 'medium',
        dsa_count: 2,
        aptitude: true,
        status: 'invited',
        email_status: 'sent',
      },
      external_coding_result: null,
      external_coding_results: {},
    };
    const syncedApp = {
      ...initialApp,
      status: 'coding_completed',
      playlogix_assessment: { ...initialApp.playlogix_assessment, status: 'completed' },
      external_coding_result: { score: 60, summary: 'Solved 60%' },
      external_coding_results: { coding_assessment: { score: 60, summary: 'Solved 60%' } },
    };

    vi.spyOn(window, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ id: 'r1', name: 'Rec', email: 'rec@example.com', role: 'recruiter', email_verified: true }))
      .mockResolvedValueOnce(jsonResponse(initialApp))
      .mockResolvedValueOnce(jsonResponse({
        status: 'coding_completed',
        external_coding_result: syncedApp.external_coding_result,
        playlogix_assessment: syncedApp.playlogix_assessment,
      }))
      .mockResolvedValueOnce(jsonResponse(syncedApp));

    render(<App />);

    const syncBtn = await screen.findByRole('button', { name: /sync playlogix results/i });
    expect(screen.queryByLabelText(/recruiter notes/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/dsa \/ assessment topics/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /move candidate to next round/i })).not.toBeInTheDocument();

    fireEvent.click(syncBtn);

    expect(await screen.findByRole('button', { name: /move candidate to next round/i })).toBeInTheDocument();
    expect(screen.getByText(/eligible for next round/i)).toBeInTheDocument();
  });

  it('rejects candidate, shows automatic email confirmation, marks rejected state in red, and hides decision buttons', async () => {
    window.history.pushState({}, '', '/recruiter/jobs/job-1/applications/app-1');
    const activeApp = {
      id: 'app-1',
      applicant_name: 'Sam Applicant',
      email: 'sam@example.com',
      status: 'screening_ineligible',
      current_stage: 'online_assessment',
      screening: {
        score: 42,
        eligible: false,
        criteria: [],
        summary: 'Missing required stack',
        status: 'ok',
        method: 'model',
      },
      recommendation_threshold: 60,
      screening_threshold: 75,
    };
    const rejectedApp = {
      ...activeApp,
      status: 'rejected',
      rejected_stage: 'online_assessment',
      rejection_email_status: 'sent',
    };

    const fetchMock = vi.spyOn(window, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ id: 'r1', name: 'Rec', email: 'rec@example.com', role: 'recruiter', email_verified: true }))
      .mockResolvedValueOnce(jsonResponse(activeApp))
      .mockResolvedValueOnce(jsonResponse({
        id: 'dec-1',
        decision: 'reject',
        expected_stage: 'online_assessment',
        application_status: 'rejected',
        rejected_stage: 'online_assessment',
        rejection_email_status: 'sent',
      }, 201))
      .mockResolvedValueOnce(jsonResponse(rejectedApp));

    render(<App />);

    const rejectBtn = await screen.findByRole('button', { name: /^reject$/i });
    expect(rejectBtn).toHaveClass('button-danger');
    fireEvent.click(rejectBtn);

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/recruiter/jobs/job-1/applications/app-1/decisions',
        expect.objectContaining({ method: 'POST' }),
      );
    });

    expect((await screen.findAllByText(/rejection email sent automatically/i)).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('link', { name: /^rejected list$/i })).toHaveAttribute('href', '/recruiter/jobs/job-1/rejected');
    expect(screen.queryByRole('button', { name: /^reject$/i })).not.toBeInTheDocument();
  });

  it('moves rejected candidates to /rejected tab with red card styling and allows removing a project', async () => {
    window.history.pushState({}, '', '/recruiter/jobs/job-1/rejected');
    const apps = [
      {
        id: 'app-active',
        applicant_name: 'Active Candidate',
        email: 'active@example.com',
        status: 'pending',
        current_stage: 'online_assessment',
        resume_extraction_status: 'ready',
      },
      {
        id: 'app-rej',
        applicant_name: 'Rejected Candidate',
        email: 'rej@example.com',
        status: 'rejected',
        current_stage: 'online_assessment',
        rejected_stage: 'online_assessment',
        rejection_email_status: 'sent',
        resume_extraction_status: 'ready',
      },
    ];

    const fetchMock = vi.spyOn(window, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input instanceof Request ? input.url : String(input);
      if (url === '/api/auth/me') {
        return jsonResponse({ id: 'r1', name: 'Rec', email: 'rec@example.com', role: 'recruiter', email_verified: true });
      }
      if (url === '/api/recruiter/jobs/job-1' && init?.method === 'DELETE') {
        return jsonResponse({ deleted: true });
      }
      if (url === '/api/recruiter/jobs/job-1') {
        return jsonResponse({ id: 'job-1', title: 'Platform Role', status: 'published', stage_order: ['online_assessment', 'coding_assessment'] });
      }
      if (url === '/api/recruiter/jobs/job-1/applications') {
        return jsonResponse(apps);
      }
      if (url === '/api/recruiter/jobs') {
        return jsonResponse([]);
      }
      return jsonResponse({}, 404);
    });

    render(<App />);

    expect(await screen.findByText('Rejected Candidate')).toBeInTheDocument();
    expect(screen.queryByText('Active Candidate')).not.toBeInTheDocument();
    expect(screen.getByText(/rejection email sent/i)).toBeInTheDocument();
    expect(screen.getByText('Rejected Candidate').closest('li')).toHaveClass('job-card-rejected');

    fireEvent.click(screen.getByRole('button', { name: /remove project/i }));
    fireEvent.click(screen.getByRole('button', { name: /confirm remove/i }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/recruiter/jobs/job-1',
        expect.objectContaining({ method: 'DELETE' }),
      );
    });
  });

  it('excludes rejected candidates from successive coding and screening tabs', async () => {
    window.history.pushState({}, '', '/recruiter/jobs/job-1/coding');
    const apps = [
      {
        id: 'app-coding-active',
        applicant_name: 'Active Coder',
        email: 'coder@example.com',
        status: 'shortlisted',
        current_stage: 'coding_assessment',
        resume_extraction_status: 'ready',
      },
      {
        id: 'app-coding-rejected',
        applicant_name: 'Rejected Former Coder',
        email: 'rej-coder@example.com',
        status: 'rejected',
        current_stage: 'coding_assessment',
        rejected_stage: 'coding_assessment',
        rejection_email_status: 'sent',
        resume_extraction_status: 'ready',
      },
    ];

    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input instanceof Request ? input.url : String(input);
      if (url === '/api/auth/me') return jsonResponse({ id: 'r1', name: 'Rec', email: 'rec@example.com', role: 'recruiter', email_verified: true });
      if (url === '/api/recruiter/jobs/job-1') return jsonResponse({ id: 'job-1', title: 'Platform Role', status: 'published', stage_order: ['online_assessment', 'coding_assessment'] });
      if (url === '/api/recruiter/jobs/job-1/applications') return jsonResponse(apps);
      return jsonResponse({}, 404);
    });

    render(<App />);

    expect(await screen.findByText('Active Coder')).toBeInTheDocument();
    expect(screen.queryByText('Rejected Former Coder')).not.toBeInTheDocument();
  });

  it('renders collective KPI charts and supports Grid, List, and Full modal view switching in dashboard', async () => {
    window.history.pushState({}, '', '/recruiter/jobs/job-1/dashboard');
    const dashboardData = {
      job: { id: 'job-1', title: 'Platform Role', status: 'published', recommendation_threshold: 60, screening_threshold: 75 },
      counts: { total: 2, by_status: { shortlisted: 1, rejected: 1 } },
      candidates: [
        {
          application_id: 'app-1',
          candidate_name: 'Ada Active',
          status: 'shortlisted',
          current_stage: 'coding_assessment',
          match_result: { state: 'completed', score: 88, criteria: [], summary: 'Strong CV' },
          stage_results: [{ stage_key: 'coding_assessment', state: 'completed', score: 72, summary: 'Passed coding' }],
          decision_history: [],
          available_actions: [{ decision: 'advance', expected_stage: 'coding_assessment' }, { decision: 'reject', expected_stage: 'coding_assessment' }],
          notification_states: { shortlist: 'sent' },
        },
        {
          application_id: 'app-2',
          candidate_name: 'Bob Rejected',
          status: 'rejected',
          current_stage: 'rejected',
          rejected_stage: 'online_assessment',
          rejection_email_status: 'sent',
          match_result: { state: 'completed', score: 42, criteria: [], summary: 'Below bar' },
          stage_results: [],
          decision_history: [{ decision: 'reject', expected_stage: 'online_assessment', timestamp: '2026-12-06' }],
          available_actions: [],
          notification_states: { rejection: 'sent' },
        },
      ],
    };

    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input instanceof Request ? input.url : String(input);
      if (url === '/api/auth/me') return jsonResponse({ id: 'r1', name: 'Rec', email: 'rec@example.com', role: 'recruiter', email_verified: true });
      if (url === '/api/recruiter/jobs/job-1') return jsonResponse({ id: 'job-1', title: 'Platform Role', status: 'published', stage_order: ['online_assessment', 'coding_assessment'] });
      if (url === '/api/recruiter/jobs/job-1/dashboard') return jsonResponse(dashboardData);
      return jsonResponse({}, 404);
    });

    render(<App />);

    expect(await screen.findByLabelText('Collective KPI statistics')).toBeInTheDocument();
    expect(screen.getByLabelText('Pipeline distribution bar chart')).toBeInTheDocument();
    expect(screen.getByLabelText('Outcome breakdown doughnut chart')).toBeInTheDocument();
    expect(screen.getByText('88% / 72%')).toBeInTheDocument();
    expect(screen.getByLabelText('Active candidates count')).toHaveTextContent('1Candidates');
    expect(screen.getByLabelText('Rejected candidates count')).toHaveTextContent('1Rejected');
    expect(screen.queryByText('Bob Rejected')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'List view' }));
    expect(document.querySelectorAll('.dashboard-list-row').length).toBe(1);
    expect(screen.queryByText('Bob Rejected')).not.toBeInTheDocument();

    const viewSwitcher = screen.getByRole('group', { name: 'Dashboard view mode' });
    fireEvent.click(within(viewSwitcher).getByRole('button', { name: 'Full modal' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toBeInTheDocument();
    expect(dialog).toHaveTextContent('Ada Active');
    expect(dialog).not.toHaveTextContent('Bob Rejected');
    expect(screen.getByLabelText('Select candidate in full modal')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Close modal' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('removes a candidate rejected in List view from active List and Full modal views', async () => {
    window.history.pushState({}, '', '/recruiter/jobs/job-1/dashboard');
    let rejected = false;
    const activeCandidate = {
      application_id: 'app-1',
      candidate_name: 'Ada Active',
      status: 'shortlisted',
      current_stage: 'coding_assessment',
      match_result: { state: 'completed', score: 88, criteria: [], summary: 'Strong CV' },
      stage_results: [{ stage_key: 'coding_assessment', state: 'completed', score: 72, summary: 'Passed coding' }],
      decision_history: [],
      available_actions: [{ decision: 'reject', expected_stage: 'coding_assessment' }],
      notification_states: { shortlist: 'sent' },
    };

    vi.spyOn(window, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input instanceof Request ? input.url : String(input);
      if (url === '/api/auth/me') return jsonResponse({ id: 'r1', name: 'Rec', email: 'rec@example.com', role: 'recruiter', email_verified: true });
      if (url === '/api/recruiter/jobs/job-1') return jsonResponse({ id: 'job-1', title: 'Platform Role', status: 'published', stage_order: ['online_assessment', 'coding_assessment'] });
      if (url === '/api/recruiter/jobs/job-1/applications/app-1/decisions' && init?.method === 'POST') {
        rejected = true;
        return jsonResponse({ id: 'dec-1', decision: 'reject', expected_stage: 'coding_assessment', application_status: 'rejected', rejection_email_status: 'sent' }, 201);
      }
      if (url === '/api/recruiter/jobs/job-1/dashboard') {
        return jsonResponse({
          job: { id: 'job-1', title: 'Platform Role', status: 'published', recommendation_threshold: 60, screening_threshold: 75 },
          counts: { total: 1, by_status: rejected ? { rejected: 1 } : { shortlisted: 1 } },
          candidates: [
            rejected
              ? {
                  ...activeCandidate,
                  status: 'rejected',
                  current_stage: 'rejected',
                  rejected_stage: 'coding_assessment',
                  rejection_email_status: 'sent',
                  available_actions: [],
                  notification_states: { shortlist: 'sent', rejection: 'sent' },
                }
              : activeCandidate,
          ],
        });
      }
      return jsonResponse({}, 404);
    });

    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: 'List view' }));
    expect(screen.getByLabelText('Active candidates count')).toHaveTextContent('1Candidates');
    expect(screen.getByLabelText('Rejected candidates count')).toHaveTextContent('0Rejected');
    expect(screen.getByText('Ada Active')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Reject' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm reject' }));

    expect(await screen.findByText(/rejection email sent automatically/i)).toBeInTheDocument();
    expect(screen.getByText('No active candidates')).toBeInTheDocument();
    expect(screen.getByLabelText('Active candidates count')).toHaveTextContent('0Candidates');
    expect(screen.getByLabelText('Rejected candidates count')).toHaveTextContent('1Rejected');
    expect(screen.queryByText('Ada Active')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Grid view' }));
    expect(screen.queryByText('Ada Active')).not.toBeInTheDocument();

    const viewSwitcher = screen.getByRole('group', { name: 'Dashboard view mode' });
    fireEvent.click(within(viewSwitcher).getByRole('button', { name: 'Full modal' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(/no active candidates remaining/i);
    expect(dialog).not.toHaveTextContent('Ada Active');
  });
});
