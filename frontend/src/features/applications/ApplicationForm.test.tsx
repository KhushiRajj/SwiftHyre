import { fireEvent, render, screen } from '@testing-library/react';
import { vi } from 'vitest';
import ApplicationForm from './ApplicationForm';

describe('ApplicationForm', () => {
  it('displays validation errors for incomplete or invalid submission', () => {
    render(<ApplicationForm />);

    fireEvent.click(screen.getByRole('button', { name: /submit application/i }));

    expect(screen.getByRole('alert')).toHaveTextContent('Please upload your CV.');
    fireEvent.change(screen.getByLabelText(/cv upload/i), {
      target: { files: [new File(['not-a-pdf'], 'resume.txt', { type: 'text/plain' })] },
    });

    fireEvent.click(screen.getByRole('button', { name: /submit application/i }));
    expect(screen.getByRole('alert')).toHaveTextContent('Please upload a PDF file under 10 MiB.');
  });

  it('shows a loading state and a success message for a valid PDF upload', async () => {
    vi.spyOn(window, 'fetch').mockResolvedValue({
      ok: true,
      status: 201,
      json: async () => ({ id: 'application-1' }),
    } as Response);
    render(<ApplicationForm jobSlug="design-chief" />);

    fireEvent.change(screen.getByLabelText(/cv upload/i), {
      target: { files: [new File(['%PDF-1.4'], 'resume.pdf', { type: 'application/pdf' })] },
    });

    fireEvent.click(screen.getByRole('button', { name: /submit application/i }));

    expect(screen.getByRole('button', { name: /submitting/i })).toBeInTheDocument();
    expect(await screen.findByText(/application submitted/i)).toBeInTheDocument();
    expect(window.fetch).toHaveBeenCalledWith(
      '/api/public/jobs/design-chief/applications',
      expect.objectContaining({ method: 'POST', body: expect.any(FormData) }),
    );
  });
});
