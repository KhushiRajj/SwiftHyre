import { fireEvent, render, screen } from '@testing-library/react';
import { vi } from 'vitest';
import AssessmentEditor from './AssessmentEditor';
import CandidateAssessmentPage from './CandidateAssessmentPage';

describe('Assessment UI', () => {
  const assessment = {
    status: 'pending_review' as const,
    questions: [
      {
        id: 'q1',
        prompt: 'Which metric best signals product adoption?',
        choices: ['Activation rate', 'Coffee spend'],
      },
      {
        id: 'q2',
        prompt: 'Which activity improves usability?',
        choices: ['User testing', 'Guessing'],
      },
    ],
  };

  it('renders the recruiter assessment editor with stage selection', () => {
    render(<AssessmentEditor />);

    expect(screen.getByLabelText(/stage/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /send invite/i })).toBeInTheDocument();
  });

  it('shows questions without exposing answer keys to candidates', () => {
    render(
      <CandidateAssessmentPage
        assessment={{
          ...assessment,
          questions: [
            {
              id: 'q1',
              prompt: 'Which metric best signals product adoption?',
              choices: ['Activation rate', 'Coffee spend', 'Bug count', 'Inbox size'],
            },
          ],
        }}
        onSubmit={async () => {}}
      />
    );

    expect(screen.getByText('Which metric best signals product adoption?')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /submit assessment/i })).toBeDisabled();
    expect(screen.queryByText(/answer/i)).not.toBeInTheDocument();
  });

  it('renders accessible radio groups and requires every question', () => {
    render(<CandidateAssessmentPage assessment={assessment} onSubmit={async () => {}} />);

    expect(screen.getByRole('group', { name: assessment.questions[0].prompt })).toBeInTheDocument();
    expect(screen.getAllByRole('radio')).toHaveLength(4);
    const submit = screen.getByRole('button', { name: /submit assessment/i });
    expect(submit).toBeDisabled();

    fireEvent.click(screen.getByRole('radio', { name: 'Activation rate' }));
    expect(submit).toBeDisabled();
    fireEvent.click(screen.getByRole('radio', { name: 'User testing' }));
    expect(submit).toBeEnabled();
  });

  it('shows pending and failed submission states without exposing answers', async () => {
    let rejectSubmission!: (error: Error) => void;
    const onSubmit = vi.fn(() => new Promise<void>((_resolve, reject) => {
      rejectSubmission = reject;
    }));
    render(<CandidateAssessmentPage assessment={assessment} onSubmit={onSubmit} />);
    fireEvent.click(screen.getByRole('radio', { name: 'Activation rate' }));
    fireEvent.click(screen.getByRole('radio', { name: 'User testing' }));
    fireEvent.click(screen.getByRole('button', { name: /submit assessment/i }));

    expect(screen.getByRole('button', { name: /submitting/i })).toBeDisabled();
    rejectSubmission(new Error('Please try again.'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Please try again.');
    expect(screen.getByRole('button', { name: /submit assessment/i })).toBeEnabled();
    expect(screen.queryByText(/score|correct answer/i)).not.toBeInTheDocument();
  });

  it('shows neutral completion without score, questions, or selected answers', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<CandidateAssessmentPage assessment={assessment} onSubmit={onSubmit} />);
    fireEvent.click(screen.getByRole('radio', { name: 'Activation rate' }));
    fireEvent.click(screen.getByRole('radio', { name: 'User testing' }));
    fireEvent.click(screen.getByRole('button', { name: /submit assessment/i }));

    expect(await screen.findByText(/assessment submitted/i)).toBeInTheDocument();
    expect(screen.queryByText(assessment.questions[0].prompt)).not.toBeInTheDocument();
    expect(screen.queryByText('Activation rate')).not.toBeInTheDocument();
    expect(screen.queryByText(/100%|score/i)).not.toBeInTheDocument();
  });

  it('renders a completed token without questions or answer data', () => {
    render(
      <CandidateAssessmentPage
        assessment={{ status: 'submitted' }}
        onSubmit={async () => {}}
      />,
    );

    expect(screen.getByText(/assessment submitted/i)).toBeInTheDocument();
    expect(screen.queryByRole('radio')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /submit/i })).not.toBeInTheDocument();
  });
});
