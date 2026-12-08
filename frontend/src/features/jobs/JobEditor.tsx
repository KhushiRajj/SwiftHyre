import { useState, type FormEvent } from 'react';

type JobInput = { title: string; description: string; stage_order: string[]; recommendation_threshold: number; screening_threshold?: number; screening_criteria?: string[]; coding_assessment_url: string; status: 'draft' | 'published' | 'closed'; company_name: string; company_website: string; company_linkedin: string; openings_count: number; application_deadline: string };
export type EditableJob = JobInput;

export default function JobEditor({ onSave, initialJob }: { onSave?: (job: JobInput) => void | Promise<void>; initialJob?: EditableJob }) {
  const [title, setTitle] = useState(initialJob?.title ?? '');
  const [description, setDescription] = useState(initialJob?.description ?? '');
  const [stageOrder, setStageOrder] = useState(initialJob?.stage_order.join(',') ?? 'online_assessment,coding_assessment,coding_assessment_2,hr_round');
  const [codingAssessmentUrl, setCodingAssessmentUrl] = useState(initialJob?.coding_assessment_url ?? '');
  const [recommendationThreshold, setRecommendationThreshold] = useState(String(initialJob?.recommendation_threshold ?? 60));
  const [screeningThreshold, setScreeningThreshold] = useState(String(initialJob?.screening_threshold ?? 75));
  const [screeningCriteria, setScreeningCriteria] = useState((initialJob?.screening_criteria ?? []).join('\n'));
  const [status, setStatus] = useState<JobInput['status']>(initialJob?.status ?? 'published');
  const [companyName, setCompanyName] = useState(initialJob?.company_name ?? '');
  const [companyWebsite, setCompanyWebsite] = useState(initialJob?.company_website ?? '');
  const [companyLinkedin, setCompanyLinkedin] = useState(initialJob?.company_linkedin ?? '');
  const [openingsCount, setOpeningsCount] = useState(String(initialJob?.openings_count ?? 1));
  const [applicationDeadline, setApplicationDeadline] = useState(initialJob?.application_deadline ?? '');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError('');

    if (!title.trim() || !description.trim()) {
      setError('Title and description are required.');
      return;
    }
    const threshold = Number(recommendationThreshold);
    if (!Number.isFinite(threshold) || threshold < 0 || threshold > 100) {
      setError('Recommendation threshold must be between 0 and 100.');
      return;
    }
    const cvThreshold = Number(screeningThreshold);
    if (!Number.isInteger(cvThreshold) || cvThreshold < 0 || cvThreshold > 100) {
      setError('CV screening threshold must be a whole number between 0 and 100.');
      return;
    }
    const openings = Number(openingsCount);
    if (!Number.isInteger(openings) || openings < 1) {
      setError('Number of openings must be at least 1.');
      return;
    }
    const stages = stageOrder.split(',').map((stage) => stage.trim()).filter((stage) => Boolean(stage) && stage !== 'ai_interview');
    if (!stages.length) {
      setError('Add at least one hiring stage.');
      return;
    }
    setSaving(true);
    try {
      await onSave?.({ title: title.trim(), description: description.trim(), stage_order: stages, recommendation_threshold: threshold, screening_threshold: cvThreshold, screening_criteria: screeningCriteria.split('\n').map((item) => item.trim()).filter(Boolean).slice(0, 20), coding_assessment_url: codingAssessmentUrl.trim(), status, company_name: companyName.trim(), company_website: companyWebsite.trim(), company_linkedin: companyLinkedin.trim(), openings_count: openings, application_deadline: applicationDeadline });
      setSaved(true);
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : 'Could not save this job.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit}>
      <fieldset className="job-form-section"><legend>Company</legend>
        <label>Company name<input value={companyName} onChange={(e) => setCompanyName(e.target.value)} placeholder="Northstar Labs" /></label>
        <div className="job-form-grid">
          <label>Company website<input type="url" value={companyWebsite} onChange={(e) => setCompanyWebsite(e.target.value)} placeholder="https://company.com" /></label>
          <label>Company LinkedIn<input type="url" value={companyLinkedin} onChange={(e) => setCompanyLinkedin(e.target.value)} placeholder="https://linkedin.com/company/name" /></label>
        </div>
      </fieldset>
      <fieldset className="job-form-section"><legend>Role details</legend>
        <label>Job title<input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Senior Product Designer" required /></label>
        <label>Job description<textarea value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Describe the role, responsibilities, and experience you are looking for." required /></label>
        <div className="job-form-grid">
          <label>Number of openings<input type="number" min="1" step="1" value={openingsCount} onChange={(e) => setOpeningsCount(e.target.value)} required /></label>
          <label>Application deadline<input type="date" value={applicationDeadline} onChange={(e) => setApplicationDeadline(e.target.value)} /></label>
        </div>
        <label>Job status<select value={status} onChange={(event) => setStatus(event.target.value as JobInput['status'])}><option value="draft">Draft</option><option value="published">Published</option><option value="closed">Closed</option></select></label>
      </fieldset>
      <label>
        External coding assessment link
        <input type="url" placeholder="https://assessment-provider.example/test" value={codingAssessmentUrl} onChange={(e) => setCodingAssessmentUrl(e.target.value)} />
      </label>
      <label>
        Hiring stage order
        <small>Candidates who pass coding_assessment_2 move directly to hr_round.</small>
        <input
          aria-label="Stage order"
          value={stageOrder}
          onChange={(e) => setStageOrder(e.target.value)}
        />
      </label>
      <label>
        CV screening criteria
        <small>One job-related requirement per line. The AI will use these to assess resume evidence.</small>
        <textarea aria-label="CV screening criteria" value={screeningCriteria} onChange={(e) => setScreeningCriteria(e.target.value)} placeholder={'Relevant experience with React\nExperience designing REST APIs\nClear written communication'} />
      </label>
      <label>
        Minimum CV match score (default 75%)
        <input aria-label="CV screening threshold" type="number" min="0" max="100" value={screeningThreshold} onChange={(e) => setScreeningThreshold(e.target.value)} />
      </label>
      <label>
        Minimum score to pass a hiring stage (default 60%)
        <input
          aria-label="Recommendation threshold"
          type="number"
          min="0"
          max="100"
          value={recommendationThreshold}
          onChange={(e) => setRecommendationThreshold(e.target.value)}
        />
      </label>
      {error ? <p role="alert">{error}</p> : null}
      {saved ? <p role="status">Job saved.</p> : null}
      <button type="submit" disabled={saving}>{saving ? 'Saving...' : 'Save job'}</button>
    </form>
  );
}
