import { useState } from 'react';

export type JobSummary = {
  id: string;
  title: string;
  status: 'draft' | 'published' | 'closed';
  public_slug?: string;
  company_name?: string;
  openings_count?: number;
  application_deadline?: string;
};

export default function JobListPage({
  jobs,
  onCreateSample,
  creatingSample = false,
  onDelete,
  deletingJobId = '',
}: {
  jobs: JobSummary[];
  onCreateSample?: () => void;
  creatingSample?: boolean;
  onDelete?: (job: JobSummary) => void;
  deletingJobId?: string;
}) {
  const [confirmingJobId, setConfirmingJobId] = useState('');

  return (
    <div className="page-view">
      <header className="page-heading">
        <div>
          <p className="section-eyebrow">Recruiting workspace</p>
          <h1>Jobs</h1>
          <p className="page-description">Each role has its own workspace, candidate pipeline, and hiring phases.</p>
        </div>
        <a href="/recruiter/jobs/new" className="button button-primary">＋ <span>Create a job</span></a>
      </header>

      {jobs.length === 0 ? (
        <section className="empty-state">
          <span className="empty-state-mark">J</span>
          <h2>Your workspace starts with a job</h2>
          <p>Create a role to publish a candidate application page and start reviewing applicants.</p>
          <div className="empty-state-actions">
            <a href="/recruiter/jobs/new" className="button button-primary">Create a job</a>
            {onCreateSample ? (
              <button type="button" className="button button-secondary" onClick={onCreateSample} disabled={creatingSample}>
                {creatingSample ? 'Creating sample...' : 'Create sample job'}
              </button>
            ) : null}
          </div>
        </section>
      ) : (
        <section className="jobs-panel">
          <div className="panel-heading">
            <div><h2>Your job projects</h2><p>{jobs.length} {jobs.length === 1 ? 'role' : 'roles'} in your workspace</p></div>
          </div>
          <ul className="job-list">
            {jobs.map((job) => (
              <li className="job-card" key={job.id}>
                <div className="job-card-main">
                  <div className="job-title-line">
                    <h3>{job.title}</h3>
                    <span className={`status-pill status-${job.status}`}>{job.status}</span>
                  </div>
                  <p>Job project · Manage its pipeline and hiring phases</p>
                  {job.company_name ? <p>{job.company_name}{job.openings_count ? ` · ${job.openings_count} opening${job.openings_count === 1 ? '' : 's'}` : ''}{job.application_deadline ? ` · Apply by ${job.application_deadline}` : ''}</p> : null}
                </div>
                <div className="job-card-actions">
                  <a className="button button-primary button-small" href={`/recruiter/jobs/${job.id}/dashboard`}>Open project</a>
                  <a href={`/recruiter/jobs/${job.id}/edit`}>Edit role</a>
                  <a href={`/recruiter/jobs/${job.id}/screening`}>CV screening</a>
                  {job.status === 'published' && job.public_slug ? <a href={`/jobs/${job.public_slug}`}>Public listing</a> : null}
                  {onDelete ? (
                    confirmingJobId === job.id ? (
                      <>
                        <button
                          type="button"
                          className="button button-danger button-small"
                          disabled={deletingJobId === job.id}
                          onClick={() => {
                            setConfirmingJobId('');
                            onDelete(job);
                          }}
                        >
                          {deletingJobId === job.id ? 'Removing...' : 'Confirm remove'}
                        </button>
                        <button
                          type="button"
                          className="button button-secondary button-small"
                          disabled={deletingJobId === job.id}
                          onClick={() => setConfirmingJobId('')}
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="job-delete-action"
                        disabled={deletingJobId === job.id}
                        onClick={() => setConfirmingJobId(job.id)}
                      >
                        {deletingJobId === job.id ? 'Removing...' : 'Remove project'}
                      </button>
                    )
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
