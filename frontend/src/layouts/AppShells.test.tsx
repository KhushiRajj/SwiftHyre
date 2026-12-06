import { render, screen } from '@testing-library/react';
import { CandidateShell, RecruiterShell } from './AppShells';

describe('Portal shell separation', () => {
  it('shows only logout button in CandidateShell navbar without unwanted links', () => {
    render(
      <CandidateShell>
        <div>Candidate content</div>
      </CandidateShell>
    );

    expect(screen.getByRole('button', { name: /log out/i })).toBeInTheDocument();
    expect(document.querySelector('svg.brand-svg')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /recruiter portal/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /my portal/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /email test inbox/i })).not.toBeInTheDocument();
  });

  it('keeps candidate portal links out of RecruiterShell navigation and renders company profile name', () => {
    render(
      <RecruiterShell active="jobs" profileName="Northstar Labs" profileSubtitle="Jane Recruiter">
        <div>Recruiter content</div>
      </RecruiterShell>
    );

    expect(screen.queryByRole('link', { name: /applicant portal/i })).not.toBeInTheDocument();
    expect(screen.queryByText('Recruiter account')).not.toBeInTheDocument();
    expect(screen.getByText('Northstar Labs')).toBeInTheDocument();
    expect(screen.getByText('NL')).toBeInTheDocument();
    expect(screen.getByText('Jane Recruiter')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /log out/i }).length).toBeGreaterThanOrEqual(1);
    expect(document.querySelector('svg.brand-svg')).toBeInTheDocument();
  });
});
