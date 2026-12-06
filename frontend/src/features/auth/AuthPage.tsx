import { useEffect, useState } from 'react';
import { requestJson } from '../../api';
import './auth.css';

type AuthCredentials = {
  mode: 'login' | 'register';
  name: string;
  company_name?: string;
  email: string;
  password: string;
  role: 'recruiter' | 'applicant';
};

type AuthPageProps = {
  lockedRole?: 'recruiter' | 'applicant';
  initialMode?: 'login' | 'register';
  onSubmit?: (credentials: AuthCredentials) => Promise<{ user?: { role?: string }; verification_required?: boolean; email_status?: string; email_error?: string; email_test_mode?: boolean } | void>;
  onSuccess?: (mode: AuthCredentials['mode'], user?: { role?: string }) => void | Promise<void>;
};

export default function AuthPage({ lockedRole, initialMode, onSubmit, onSuccess }: AuthPageProps = {}) {
  const [mode, setMode] = useState<'login' | 'register'>(initialMode ?? 'register');
  const [name, setName] = useState('');
  const [companyName, setCompanyName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [resetMode, setResetMode] = useState(window.location.pathname === '/auth/reset-password');
  const [role, setRole] = useState<'recruiter' | 'applicant'>(() => {
    if (lockedRole) return lockedRole;
    return new URLSearchParams(window.location.search).get('role') === 'applicant' ? 'applicant' : 'recruiter';
  });
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [verifying, setVerifying] = useState(
    window.location.pathname !== '/auth/reset-password' && Boolean(new URLSearchParams(window.location.search).get('token')),
  );
  const isResetLink = window.location.pathname === '/auth/reset-password';

  const activeRole = lockedRole ?? role;

  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get('token');
    if (!token || isResetLink) return;
    requestJson('/api/auth/verify-email', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }),
    }).then(() => { setMode('login'); setSuccess('Email verified. You can now sign in.'); })
      .catch((error: unknown) => setError(error instanceof Error ? error.message : 'Email verification failed.'))
      .finally(() => setVerifying(false));
  }, []);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError('');
    setSuccess('');

    if (resetMode && !isResetLink) {
      if (!email.trim()) { setError('Enter your email address.'); return; }
      try {
        const result = await requestJson<{ email_test_mode?: boolean }>('/api/auth/request-password-reset', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email }),
        });
        setSuccess(result.email_test_mode
          ? 'If an account exists for that email, a reset link is available in the Email test inbox.'
          : 'If an account exists for that email, a password reset link has been sent.');
      } catch (resetError) {
        setError(resetError instanceof Error ? resetError.message : 'Could not request a password reset.');
      }
      return;
    }

    if (isResetLink) {
      if (password.length < 8) { setError('Password must be at least 8 characters.'); return; }
      try {
        await requestJson('/api/auth/reset-password', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token: new URLSearchParams(window.location.search).get('token'), password }),
        });
        setSuccess('Password updated. You can now sign in with your new password.');
        setPassword('');
        setResetMode(false);
        window.history.replaceState({}, '', lockedRole === 'applicant' ? '/applicants/login' : '/recruiter/login');
        window.dispatchEvent(new PopStateEvent('popstate'));
      } catch (resetError) {
        setError(resetError instanceof Error ? resetError.message : 'Could not reset password.');
      }
      return;
    }

    if (!email.trim() || !password.trim() || (mode === 'register' && !name.trim())) {
      setError('Please complete all fields.');
      return;
    }

    try {
      const submitFn = onSubmit ?? (async ({ mode: m, name: n, company_name: c, email: e, password: p, role: r }) => {
        return requestJson<{ user?: { role?: string }; verification_required?: boolean; email_status?: string; email_error?: string; email_test_mode?: boolean }>(
          m === 'register' ? '/api/auth/register' : '/api/auth/login',
          {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(
              m === 'register'
                ? { name: n, ...(r === 'recruiter' && c?.trim() ? { company_name: c.trim() } : {}), email: e, password: p, role: r }
                : { email: e, password: p, ...(lockedRole ? { expected_role: lockedRole } : {}) },
            ),
          },
        );
      });
      const result = await submitFn({ mode, name: name.trim(), company_name: companyName.trim(), email: email.trim(), password, role: activeRole });
      if (mode === 'register') {
        if (result?.email_status === 'sent') {
          setSuccess(result?.email_test_mode
            ? 'Account created. The verification email was captured locally; open Email test inbox to use its link.'
            : 'Account created. Check your inbox for a verification link before signing in.');
        } else {
          setSuccess(`Account created. Verification email was not sent${result?.email_error ? `: ${result.email_error}` : '.'} Use Resend verification below.`);
        }
      } else {
        setSuccess('Signed in.');
        await onSuccess?.(mode, result?.user);
      }
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : 'Authentication failed.');
    }
  };

  const resendVerification = async () => {
    setError('');
    try {
      const result = await requestJson<{ status: string; error?: string; email_test_mode?: boolean }>('/api/auth/resend-verification', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email }),
      });
      setSuccess(result.status === 'sent' || result.status === 'ok'
        ? result.email_test_mode ? 'Verification email captured locally. Open Email test inbox to use its link.' : 'If this account needs verification, a fresh link has been sent.'
        : `Verification email could not be sent${result.error ? `: ${result.error}` : '.'}`);
    } catch (resendError) {
      setError(resendError instanceof Error ? resendError.message : 'Could not resend verification email.');
    }
  };

  if (verifying) return <main className="auth-page surface-card"><h1>Verify your email</h1><p role="status">Checking your verification link…</p></main>;

  return (
    <main className="auth-page surface-card">
      <p className="section-eyebrow">{activeRole === 'recruiter' ? 'Recruiter portal' : 'Candidate portal'}</p>
      <h1>{resetMode || isResetLink ? (isResetLink ? 'Choose a new password' : 'Reset your password') : mode === 'register' ? (activeRole === 'recruiter' ? 'Create recruiter account' : 'Create candidate account') : (activeRole === 'recruiter' ? 'Recruiter sign in' : 'Candidate sign in')}</h1>
      {mode === 'register' && !lockedRole ? <label className="auth-field">I am joining as
        <select value={role} onChange={(event) => setRole(event.target.value as 'recruiter' | 'applicant')}>
          <option value="recruiter">Recruiter</option><option value="applicant">Job applicant</option>
        </select>
      </label> : null}
      <form className="auth-form" onSubmit={handleSubmit}>
        {!resetMode && !isResetLink && mode === 'register' ? (
          <label className="auth-field">
            Name
            <input className="form-field" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
        ) : null}
        {!resetMode && !isResetLink && mode === 'register' && activeRole === 'recruiter' ? (
          <label className="auth-field">
            Company name
            <input className="form-field" placeholder="e.g. Acme Labs" value={companyName} onChange={(e) => setCompanyName(e.target.value)} />
          </label>
        ) : null}
        {!isResetLink ? <label className="auth-field">
          Email
          <input className="form-field" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label> : null}
        {!resetMode || isResetLink ? <label className="auth-field">
          Password
          <span className="auth-password-field">
            <input className="form-field" type={showPassword ? 'text' : 'password'} autoComplete={mode === 'register' || isResetLink ? 'new-password' : 'current-password'} value={password} onChange={(e) => setPassword(e.target.value)} />
            <button type="button" className="secondary-button auth-password-toggle" aria-label={showPassword ? 'Hide password' : 'Show password'} aria-pressed={showPassword} onClick={() => setShowPassword((shown) => !shown)}>{showPassword ? 'Hide' : 'Show'}</button>
          </span>
        </label> : null}
        {error ? <p role="alert" className="status-error">{error}</p> : null}
        <button type="submit" className="primary-button">{resetMode && !isResetLink ? 'Send reset link' : isResetLink ? 'Update password' : mode === 'register' ? 'Create account' : 'Sign in'}</button>
      </form>
      {mode === 'login' && !resetMode ? <button type="button" className="secondary-button" onClick={() => { setError(''); setSuccess(''); setResetMode(true); }}>Reset password</button> : null}
      {success ? <p role="status">{success}</p> : null}
      {(mode === 'register' && success || mode === 'login' && /verify your email/i.test(error))
        ? <button type="button" className="secondary-button" onClick={() => { void resendVerification(); }}>Resend verification email</button>
        : null}
      {!isResetLink ? <button type="button" className="secondary-button mt-4" onClick={() => { if (resetMode) setResetMode(false); else setMode(mode === 'register' ? 'login' : 'register'); setError(''); setSuccess(''); }}>
        {resetMode ? 'Back to sign in' : mode === 'register' ? 'Already have an account?' : 'Need an account?'}
      </button> : null}
    </main>
  );
}
