import { fireEvent, render, screen } from '@testing-library/react';
import AuthPage from './AuthPage';

describe('AuthPage', () => {
  it('shows validation errors for incomplete auth form', () => {
    render(<AuthPage />);

    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));

    expect(screen.getByRole('alert')).toHaveTextContent('Please complete all fields.');
  });

  it('lets users reveal and hide their password', () => {
    render(<AuthPage />);
    const password = screen.getByLabelText('Password');

    expect(password).toHaveAttribute('type', 'password');
    fireEvent.click(screen.getByRole('button', { name: 'Show password' }));
    expect(password).toHaveAttribute('type', 'text');
    fireEvent.click(screen.getByRole('button', { name: 'Hide password' }));
    expect(password).toHaveAttribute('type', 'password');
  });
});
