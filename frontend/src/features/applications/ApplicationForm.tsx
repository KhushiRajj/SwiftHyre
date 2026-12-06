import { ChangeEvent, FormEvent, useState } from 'react';
import { requestJson } from '../../api';

export default function ApplicationForm({ jobSlug, onSubmit }: { jobSlug?: string; onSubmit?: (data: FormData) => Promise<unknown> }) {
  const [cv, setCv] = useState<File | null>(null);
  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    setCv(event.target.files?.[0] ?? null);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitted(false);
    setError('');

    if (!cv) {
      setError('Please upload your CV.');
      return;
    }

    const isPdf = cv.type === 'application/pdf' || cv.name.toLowerCase().endsWith('.pdf');
    if (!isPdf || cv.size > 10 * 1024 * 1024) {
      setError('Please upload a PDF file under 10 MiB.');
      return;
    }

    setIsSubmitting(true);
    try {
      const formData = new FormData();
      formData.append('cv', cv);
      if (onSubmit) await onSubmit(formData);
      else if (jobSlug) await requestJson(`/api/public/jobs/${encodeURIComponent(jobSlug)}/applications`, { method: 'POST', body: formData });
      else throw new Error('This application form is not connected to a job.');
      setSubmitted(true);
      setCv(null);
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : 'Could not submit your application.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit}>
      <label htmlFor="cv-upload">Upload your CV (PDF, up to 10 MiB)</label>
      <input id="cv-upload" type="file" accept=".pdf,application/pdf" onChange={handleFileChange} />

      {error ? <p role="alert">{error}</p> : null}
      {submitted ? <p>Application submitted.</p> : null}
      {submitted ? <a href="/applicants">Open your applicant portal</a> : null}

      <button type="submit" disabled={isSubmitting}>
        {isSubmitting ? 'Submitting...' : 'Submit application'}
      </button>
    </form>
  );
}
