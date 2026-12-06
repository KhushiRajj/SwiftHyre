import { render, screen } from '@testing-library/react';
import App from '../App';

describe('Base styling foundation', () => {
  it('renders the application landing layout with clear actions', () => {
    render(<App />);

    const shell = document.querySelector('.candidate-shell');
    const page = document.querySelector('.page-shell');
    const links = screen.getAllByRole('link');

    expect(shell).toBeInTheDocument();
    expect(page).toBeInTheDocument();
    expect(links.some((link) => link.classList.contains('button-primary'))).toBe(true);
  });

  it('keeps primary actions keyboard reachable', () => {
    render(<App />);

    expect(screen.getByRole('link', { name: 'Open recruiter workspace' })).not.toHaveAttribute('tabindex', '-1');
    expect(screen.getByRole('link', { name: 'Recruiter jobs' })).not.toHaveAttribute('tabindex', '-1');
  });
});
