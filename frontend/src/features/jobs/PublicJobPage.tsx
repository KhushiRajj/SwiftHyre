type PublicJob = {
  title: string;
  description: string;
  status: 'draft' | 'published' | 'closed';
  company_name?: string;
  company_website?: string;
  company_linkedin?: string;
  openings_count?: number;
  application_deadline?: string;
};

export default function PublicJobPage({ job }: { job: PublicJob }) {
  const openings = job.openings_count ?? 1;
  return (
    <section className="public-role-summary">
      <span className="status-pill status-published">Now hiring</span>
      {job.company_name ? <p className="public-company-name">{job.company_name}</p> : null}
      <h1>{job.title}</h1>
      <p className="public-role-meta">{openings} {openings === 1 ? 'opening' : 'openings'}{job.application_deadline ? ` | Apply by ${job.application_deadline}` : ''}</p>
      {job.company_website || job.company_linkedin ? <div className="public-company-links">{job.company_website ? <a href={job.company_website} target="_blank" rel="noreferrer">Company website</a> : null}{job.company_linkedin ? <a href={job.company_linkedin} target="_blank" rel="noreferrer">LinkedIn</a> : null}</div> : null}
      <div className="public-role-description">
        <h2>About the role</h2>
        <p>{job.description}</p>
      </div>
    </section>
  );
}