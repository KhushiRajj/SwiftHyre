import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { requestJson } from '../../api';
import AuthPage from '../auth/AuthPage';
import BrandMark from '../../components/BrandMark';

type Applicant = { id: string; name: string; email: string; role: string; email_verified: boolean };
type PublicJob = { id: string; title: string; description: string; status: string; public_slug: string; company_name?: string; company_website?: string; company_linkedin?: string; openings_count?: number; application_deadline?: string };
type Application = { id: string; job_id: string; public_slug: string; job_title: string; company_name?: string; status: string; current_stage: string; screening_score?: number | null; screening_status?: string; screening_eligible?: boolean; screening_threshold?: number; created_at: string };
type ApplicantDocument = { id: string; filename: string; size_bytes: number; created_at: string };

function stageLabel(value: string) {
  const labels: Record<string, string> = { online_assessment: 'CV screening', coding_assessment: 'Coding round 1', coding_assessment_2: 'Coding round 2', ai_interview: 'AI interview', hr_round: 'HR round', rejected: 'Rejected' };
  return labels[value] ?? value.replace(/_/g, ' ');
}

export default function ApplicantPortal() {
  const [user, setUser] = useState<Applicant | null>(null);
  const [jobs, setJobs] = useState<PublicJob[]>([]);
  const [applications, setApplications] = useState<Application[]>([]);
  const [documents, setDocuments] = useState<ApplicantDocument[]>([]);
  const [selectedDocument, setSelectedDocument] = useState('');
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [applyingTo, setApplyingTo] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [showAuthModal, setShowAuthModal] = useState(false);

  const loadPortal = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const account = await requestJson<Applicant>('/api/auth/me');
      if (account.role !== 'applicant') {
        setUser(account);
        return;
      }
      setUser(account);
      if (!account.email_verified) {
        setError('Verify your email address to use your candidate workspace.');
        return;
      }
      const [jobList, applicationList, documentList] = await Promise.all([
        requestJson<PublicJob[]>('/api/public/jobs'),
        requestJson<Application[]>('/api/applicant/applications'),
        requestJson<ApplicantDocument[]>('/api/applicant/documents'),
      ]);
      setJobs(jobList);
      setApplications(applicationList);
      setDocuments(documentList);
      setSelectedDocument((current) => current || documentList[0]?.id || '');
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void loadPortal(); }, [loadPortal]);

  useEffect(() => {
    if (!user || user.role !== 'applicant' || !user.email_verified) return;
    const refresh = () => {
      requestJson<Application[]>('/api/applicant/applications').then(setApplications).catch(() => undefined);
      requestJson<PublicJob[]>('/api/public/jobs').then(setJobs).catch(() => undefined);
    };
    const interval = window.setInterval(refresh, 15000);
    window.addEventListener('focus', refresh);
    return () => { window.clearInterval(interval); window.removeEventListener('focus', refresh); };
  }, [user]);

  const switchToCandidateAccount = async () => {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' });
    setUser(null);
    setShowAuthModal(true);
  };

  const uploadDocument = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const file = (new FormData(form).get('document')) as File | null;
    if (!file || !file.name) { setError('Choose a PDF to upload.'); return; }
    setUploading(true); setError(''); setNotice('');
    try {
      const body = new FormData(); body.append('document', file);
      const saved = await requestJson<ApplicantDocument>('/api/applicant/documents', { method: 'POST', body });
      setDocuments((current) => [saved, ...current]);
      setSelectedDocument(saved.id);
      form.reset();
      setNotice('Document saved to your library. You can use it for future applications.');
    } catch (uploadError) {
      setError(uploadError instanceof Error ? uploadError.message : 'Could not upload your document.');
    } finally { setUploading(false); }
  };

  const deleteDocument = async (document: ApplicantDocument) => {
    if (!window.confirm(`Delete ${document.filename} from your document library?`)) return;
    try {
      await requestJson(`/api/applicant/documents/${document.id}`, { method: 'DELETE' });
      setDocuments((current) => current.filter((item) => item.id !== document.id));
      if (selectedDocument === document.id) setSelectedDocument('');
      setNotice('Document removed.');
    } catch (deleteError) { setError(deleteError instanceof Error ? deleteError.message : 'Could not delete this document.'); }
  };

  const applyToJob = async (job: PublicJob) => {
    if (!selectedDocument) { setError('Upload a PDF document before applying.'); return; }
    setApplyingTo(job.id); setError(''); setNotice('');
    try {
      const body = new FormData(); body.append('document_id', selectedDocument);
      await requestJson(`/api/public/jobs/${encodeURIComponent(job.public_slug)}/applications`, { method: 'POST', body });
      setNotice(`Application submitted for ${job.title}.`);
      await loadPortal();
    } catch (applyError) { setError(applyError instanceof Error ? applyError.message : 'Could not submit your application.'); }
    finally { setApplyingTo(''); }
  };

  if (loading) return <div className="applicant-portal-loading" role="status">Loading your workspace...</div>;

  if (user && user.role !== 'applicant') {
    return (
      <div className="portal-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="candidate-switch-title">
        <div className="portal-modal surface-card">
          <p className="section-eyebrow">Candidate portal</p>
          <h2 id="candidate-switch-title">Recruiter account active</h2>
          <p>You are currently signed in as a recruiter ({user.email}). Switch to a candidate account to browse and track applications.</p>
          <div className="portal-modal-actions">
            <button type="button" className="button button-primary" onClick={() => { void switchToCandidateAccount(); }}>
              Switch to Candidate Account
            </button>
            <a className="button button-secondary" href="/recruiter">Return to Recruiter Portal</a>
          </div>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <>
        <main className="applicant-portal-gate candidate-landing-card">
          <span className="applicant-portal-mark"><BrandMark size={44} /></span>
          <p className="section-eyebrow">Candidate portal</p>
          <h1>Your next role, tracked in one calm space.</h1>
          <p>Sign in or create a candidate account to browse open positions, upload your CV once, and track every hiring round.</p>
          <div className="portal-gate-actions">
            <button type="button" className="button button-primary" onClick={() => setShowAuthModal(true)}>
              Sign in or create candidate account
            </button>
            <a className="button button-secondary" href="/">Back to SwiftHyre</a>
          </div>
        </main>
        {showAuthModal ? (
          <div className="portal-modal-backdrop" role="dialog" aria-modal="true" aria-label="Candidate authentication">
            <div className="portal-modal portal-auth-modal">
              <button type="button" className="portal-modal-close" aria-label="Close" onClick={() => setShowAuthModal(false)}>×</button>
              <AuthPage
                lockedRole="applicant"
                initialMode="login"
                onSuccess={() => {
                  setShowAuthModal(false);
                  void loadPortal();
                }}
              />
            </div>
          </div>
        ) : null}
      </>
    );
  }

  const appliedJobIds = new Set(applications.map((item) => item.job_id));
  return <div className="applicant-workspace">
    <header className="applicant-welcome"><div><p className="section-eyebrow">Candidate workspace</p><h1>Welcome, {user.name}</h1><p>Explore open roles, keep your applications moving, and manage your documents.</p></div><span className="applicant-account-chip">{user.email}</span></header>
    {error ? <p role="alert" className="status-error">{error}</p> : null}{notice ? <p role="status">{notice}</p> : null}
    <section className="applicant-summary" aria-label="Applicant summary"><article><span>Applications</span><strong>{applications.length}</strong><small>Roles you have applied to</small></article><article><span>Open roles</span><strong>{jobs.length}</strong><small>Available opportunities</small></article><article><span>Documents</span><strong>{documents.length}</strong><small>Saved PDF files</small></article></section>
    <div className="applicant-workspace-grid">
      <section className="applicant-panel applicant-jobs-panel"><div className="applicant-panel-heading"><div><p className="section-eyebrow">Explore</p><h2>Open roles</h2><p>Browse every current opportunity and apply with a saved document.</p></div></div>
        {jobs.length ? <ul className="applicant-job-list">{jobs.map((job) => { const applied = appliedJobIds.has(job.id); return <li className="applicant-job-card" key={job.id}><div className="applicant-job-meta"><span>{job.company_name || 'SwiftHyre opportunity'}</span>{job.application_deadline ? <span>Apply by {job.application_deadline}</span> : null}</div><h3>{job.title}</h3><p className="applicant-job-description">{job.description}</p><div className="applicant-job-footer"><span>{job.openings_count ?? 1} {(job.openings_count ?? 1) === 1 ? 'opening' : 'openings'}</span><div>{job.company_website ? <a href={job.company_website} target="_blank" rel="noreferrer">Website</a> : null}{job.company_linkedin ? <a href={job.company_linkedin} target="_blank" rel="noreferrer">LinkedIn</a> : null}<a href={`/jobs/${job.public_slug}`}>Role details</a></div></div>{applied ? <button className="button button-secondary button-small" disabled>Application submitted</button> : <div className="applicant-apply-row"><select aria-label={`Document for ${job.title}`} value={selectedDocument} onChange={(event) => setSelectedDocument(event.target.value)} disabled={!documents.length}><option value="">Choose saved PDF</option>{documents.map((document) => <option key={document.id} value={document.id}>{document.filename}</option>)}</select><button className="button button-primary button-small" type="button" disabled={!selectedDocument || applyingTo === job.id} onClick={() => void applyToJob(job)}>{applyingTo === job.id ? 'Applying...' : 'Apply with PDF'}</button></div>}</li>; })}</ul> : <div className="applicant-empty"><h3>No open roles right now</h3><p>New opportunities will appear here when they are published.</p></div>}
      </section>
      <aside className="applicant-side-panels">
        <section className="applicant-panel"><div className="applicant-panel-heading"><div><p className="section-eyebrow">Your activity</p><h2>My applications</h2><p>Updates from recruiters appear here automatically.</p></div></div>{applications.length ? <ul className="applicant-application-list">{applications.map((application) => { const label = application.status === 'rejected' ? 'Not selected' : application.status === 'accepted' ? 'Selected' : application.screening_eligible ? 'CV screen passed' : application.screening_status === 'ok' ? `CV screen below ${application.screening_threshold ?? 75}%` : application.screening_status === 'screening_failed' ? 'CV needs manual review' : application.status.replace(/_/g, ' '); return <li key={application.id}><div><strong>{application.job_title}</strong><small>{application.company_name || 'SwiftHyre role'}</small></div><span className={`status-pill ${application.status === 'rejected' ? 'status-rejected' : application.screening_status === 'ok' && !application.screening_eligible ? 'status-closed' : application.screening_eligible ? 'status-published' : ''}`}>{label}</span><p>Current phase: {stageLabel(application.current_stage)}{application.screening_score != null ? ` | CV match ${application.screening_score}%` : ''}</p><time>{new Date(application.created_at).toLocaleDateString()}</time></li>; })}</ul> : <div className="applicant-empty"><p>Your submitted applications will appear here.</p></div>}</section>
        <section className="applicant-panel"><div className="applicant-panel-heading"><div><p className="section-eyebrow">Ready to apply</p><h2>My documents</h2><p>Keep your CV as a PDF, up to 10 MiB.</p></div></div><form className="applicant-upload-form" onSubmit={(event) => { void uploadDocument(event); }}><input aria-label="Choose PDF document" type="file" name="document" accept=".pdf,application/pdf" required /><button className="button button-primary button-small" type="submit" disabled={uploading}>{uploading ? 'Uploading...' : 'Upload PDF'}</button></form>{documents.length ? <ul className="applicant-document-list">{documents.map((document) => <li key={document.id}><div><strong>{document.filename}</strong><small>{(document.size_bytes / 1024 / 1024).toFixed(2)} MB</small></div><a href={`/api/applicant/documents/${document.id}/download`}>Download</a><button type="button" onClick={() => void deleteDocument(document)}>Remove</button></li>)}</ul> : <div className="applicant-empty"><p>No saved documents yet. Upload a CV once and reuse it for applications.</p></div>}</section>
      </aside>
    </div>
  </div>;
}
