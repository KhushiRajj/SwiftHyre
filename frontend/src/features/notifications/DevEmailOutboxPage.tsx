import { useEffect, useState } from 'react';
import { requestJson } from '../../api';

type CapturedEmail = { id: string; to: string; subject: string; text: string };

function EmailText({ text }: { text: string }) {
  const parts = text.split(/(https?:\/\/[^\s]+)/g);
  return <p className="dev-email-text">{parts.map((part, index) => /^https?:\/\//.test(part)
    ? <a key={`${part}-${index}`} href={part}>{part}</a>
    : part)}</p>;
}

export default function DevEmailOutboxPage() {
  const [emails, setEmails] = useState<CapturedEmail[]>([]);
  const [error, setError] = useState('');

  useEffect(() => {
    requestJson<CapturedEmail[]>('/api/dev/email-outbox').then(setEmails)
      .catch((loadError: unknown) => setError(loadError instanceof Error ? loadError.message : 'Could not load the local email inbox.'));
  }, []);

  return <div className="page-view"><header className="page-heading"><div><p className="section-eyebrow">Local development</p><h1>Email test inbox</h1><p className="page-description">Captured app emails appear here. Links work locally and no email is sent.</p></div></header>
    {error ? <p role="alert" className="status-error">{error}</p> : emails.length ? <div className="jobs-panel"><ul className="job-list">{[...emails].reverse().map((email) => <li className="job-card dev-email-card" key={email.id}><div className="job-card-main"><h2>{email.subject}</h2><p>To: {email.to}</p><EmailText text={email.text} /></div></li>)}</ul></div> : <section className="empty-state"><h2>No captured emails yet</h2><p>Create an account or trigger an email action and refresh this page.</p></section>}
  </div>;
}
