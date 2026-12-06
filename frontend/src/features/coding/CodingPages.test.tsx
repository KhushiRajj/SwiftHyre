import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { vi } from 'vitest';
import CandidateCodingPage from './CandidateCodingPage';
import ChallengeEditor from './ChallengeEditor';
import CodingAssessmentConfigPanel from './CodingAssessmentConfigPanel';

describe('Coding challenge UI', () => {
  it('lets recruiters author a challenge with the required fields', () => {
    render(<ChallengeEditor />);

    expect(screen.getByLabelText(/title/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/prompt/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/allowed languages/i)).toBeInTheDocument();
    expect(screen.getByText(/private test cases/i)).toBeInTheDocument();
  });

  it('submits recruiter-authored public and private cases', () => {
    const onSave = vi.fn();
    render(<ChallengeEditor onSave={onSave} />);

    fireEvent.change(screen.getByLabelText(/title/i), { target: { value: 'Echo' } });
    fireEvent.change(screen.getByLabelText(/prompt/i), { target: { value: 'Echo input.' } });
    fireEvent.change(screen.getByLabelText(/public test cases/i), {
      target: { value: '[{"input":"hi","expected_output":"hi"}]' },
    });
    fireEvent.change(screen.getByLabelText(/private test cases/i), {
      target: { value: '[{"input":"hidden","expected_output":"hidden"}]' },
    });
    fireEvent.click(screen.getByRole('button', { name: /save challenge/i }));

    expect(onSave).toHaveBeenCalledWith({
      title: 'Echo',
      prompt: 'Echo input.',
      allowed_languages: ['python', 'javascript'],
      public_test_cases: [{ input: 'hi', expected_output: 'hi' }],
      private_test_cases: [{ input: 'hidden', expected_output: 'hidden' }],
    });
  });

  it('shows public prompt data without leaking hidden tests to candidates', () => {
    render(
      <CandidateCodingPage
        assessmentToken="stage-token"
        challenge={{
          id: 'challenge-1',
          title: 'String parser',
          prompt: 'Return the total count of digits in the input string.',
          allowed_languages: ['python'],
          public_test_cases: [{ input: 'abc123', expected_output: '3' }],
          private_test_cases: [{ input: 'a1b2c3', expected_output: 'hidden-answer' }],
        }}
      />
    );

    expect(screen.getByText(/return the total count of digits/i)).toBeInTheDocument();
    expect(screen.getByText('python')).toBeInTheDocument();
    expect(screen.queryByText(/a1b2c3/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/hidden-answer/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /submit challenge/i })).toBeInTheDocument();
  });

  it('submits the selected language, source, and stage token', () => {
    const onSubmit = vi.fn();
    render(
      <CandidateCodingPage
        assessmentToken="stage-token"
        challenge={{
          id: 'challenge-2',
          title: 'Echo',
          prompt: 'Echo input.',
          allowed_languages: ['python', 'javascript'],
        }}
        onSubmit={onSubmit}
      />
    );

    fireEvent.change(screen.getByLabelText(/source code/i), {
      target: { value: 'print(input())' },
    });
    fireEvent.change(screen.getByLabelText(/language/i), {
      target: { value: 'javascript' },
    });
    fireEvent.click(screen.getByRole('button', { name: /submit challenge/i }));

    expect(onSubmit).toHaveBeenCalledWith({
      challengeId: 'challenge-2',
      assessmentToken: 'stage-token',
      language: 'javascript',
      source: 'print(input())',
    });
  });
});

describe('CodingAssessmentConfigPanel Playlogix controls', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('generates and emails a Playlogix link with default settings', async () => {
    const fetchMock = vi.spyOn(window, 'fetch').mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        status: 'sent',
        error: null,
        playlogix_assessment: {
          provider_assessment_id: 'plx-101',
          assessment_link: 'https://playlogix.mock/assessment/plx-101',
          difficulty_level: 'medium',
          dsa_count: 2,
          aptitude: true,
          status: 'invited',
          email_status: 'sent',
        },
      }),
    } as Response);

    const onUpdated = vi.fn();
    render(
      <CodingAssessmentConfigPanel
        jobId="job-1"
        applicationId="app-1"
        playlogixAssessment={null}
        onUpdated={onUpdated}
      />
    );

    expect(screen.getByLabelText(/difficulty level/i)).toHaveValue('medium');
    expect(screen.getByLabelText(/dsa questions/i)).toHaveValue(2);
    expect(screen.getByLabelText(/include aptitude/i)).toBeChecked();

    fireEvent.click(screen.getByRole('button', { name: /generate & email playlogix link/i }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/recruiter/jobs/job-1/applications/app-1/playlogix/assessment',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ difficulty_level: 'medium', dsa_count: 2, aptitude: true }),
        })
      );
    });

    expect(await screen.findByText('https://playlogix.mock/assessment/plx-101')).toBeInTheDocument();
    expect(onUpdated).toHaveBeenCalled();
  });

  it('syncs Playlogix results when invited and calls onUpdated', async () => {
    const fetchMock = vi.spyOn(window, 'fetch').mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        status: 'completed',
        external_coding_result: { score: 88, summary: 'Passed' },
        playlogix_assessment: {
          provider_assessment_id: 'plx-1',
          assessment_link: 'https://playlogix.mock/assessment/plx-1',
          difficulty_level: 'medium',
          dsa_count: 2,
          aptitude: true,
          status: 'completed',
          email_status: 'sent',
        },
      }),
    } as Response);

    const onUpdated = vi.fn();
    render(
      <CodingAssessmentConfigPanel
        jobId="job-1"
        applicationId="app-1"
        playlogixAssessment={{
          provider_assessment_id: 'plx-1',
          assessment_link: 'https://playlogix.mock/assessment/plx-1',
          difficulty_level: 'medium',
          dsa_count: 2,
          aptitude: true,
          status: 'invited',
          email_status: 'sent',
        }}
        onUpdated={onUpdated}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /sync playlogix results/i }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/recruiter/jobs/job-1/applications/app-1/playlogix/sync',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({}),
        })
      );
    });

    expect(onUpdated).toHaveBeenCalled();
  });

  it('shows Retry Email when Playlogix email failed', () => {
    render(
      <CodingAssessmentConfigPanel
        jobId="job-1"
        applicationId="app-1"
        playlogixAssessment={{
          provider_assessment_id: 'plx-2',
          assessment_link: 'https://playlogix.mock/assessment/plx-2',
          difficulty_level: 'medium',
          dsa_count: 2,
          aptitude: true,
          status: 'email_failed',
          email_status: 'failed',
        }}
      />
    );

    expect(screen.getByRole('button', { name: /retry email/i })).toBeInTheDocument();
  });

  it('derives email status from assessment status when email_status is omitted', () => {
    const { rerender } = render(
      <CodingAssessmentConfigPanel
        jobId="job-1"
        applicationId="app-1"
        playlogixAssessment={{
          provider_assessment_id: 'plx-3',
          assessment_link: 'https://playlogix.mock/assessment/plx-3',
          difficulty_level: 'medium',
          dsa_count: 2,
          aptitude: true,
          status: 'invited',
        }}
      />
    );

    expect(screen.getByText(/email status:/i)).toHaveTextContent('Email status: sent');

    rerender(
      <CodingAssessmentConfigPanel
        jobId="job-1"
        applicationId="app-1"
        playlogixAssessment={{
          provider_assessment_id: 'plx-3',
          assessment_link: 'https://playlogix.mock/assessment/plx-3',
          difficulty_level: 'medium',
          dsa_count: 2,
          aptitude: true,
          status: 'email_failed',
          email_error: 'SMTP timeout',
        }}
      />
    );

    expect(screen.getByText(/email status:/i)).toHaveTextContent('Email status: failed');
    expect(screen.getByText('SMTP timeout')).toBeInTheDocument();
  });

  it('displays server message when Playlogix assessment is still in progress on sync', async () => {
    vi.spyOn(window, 'fetch').mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        status: 'in_progress',
        in_progress: true,
        message: 'Playlogix assessment is in progress.',
        playlogix_assessment: {
          provider_assessment_id: 'plx-4',
          assessment_link: 'https://play-logix.vercel.app/assessment/plx-4',
          difficulty_level: 'medium',
          dsa_count: 2,
          aptitude: true,
          status: 'invited',
          email_status: 'sent',
        },
      }),
    } as Response);

    render(
      <CodingAssessmentConfigPanel
        jobId="job-1"
        applicationId="app-1"
        playlogixAssessment={{
          provider_assessment_id: 'plx-4',
          assessment_link: 'https://play-logix.vercel.app/assessment/plx-4',
          difficulty_level: 'medium',
          dsa_count: 2,
          aptitude: true,
          status: 'invited',
          email_status: 'sent',
        }}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /sync playlogix results/i }));
    expect(await screen.findByRole('status')).toHaveTextContent('Playlogix assessment is in progress.');
  });

  it('omits legacy brief fields (topics, resume points, technologies) from CodingAssessmentConfigPanel', () => {
    render(
      <CodingAssessmentConfigPanel
        jobId="job-1"
        applicationId="app-1"
        playlogixAssessment={null}
      />
    );

    expect(screen.queryByText(/external assessment brief/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/dsa \/ assessment topics/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/resume points to assess/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/candidate technologies/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /generate & email playlogix link/i })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: /easy/i })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: /medium/i })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: /hard/i })).toBeInTheDocument();
  });
});
