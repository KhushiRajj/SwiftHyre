import { useState, type FormEvent } from 'react';

export type AssessmentQuestion = {
  id: string;
  prompt: string;
  choices: string[];
};

export type CandidateAssessment =
  | { status: 'pending_review'; questions: AssessmentQuestion[] }
  | { status: 'submitted' };

type CandidateAssessmentPageProps = {
  assessment: CandidateAssessment;
  onSubmit: (answers: Record<string, string>) => Promise<void>;
};

export default function CandidateAssessmentPage({
  assessment,
  onSubmit,
}: CandidateAssessmentPageProps) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [submitting, setSubmitting] = useState(false);
  const [submissionError, setSubmissionError] = useState('');
  const [completed, setCompleted] = useState(assessment.status === 'submitted');

  if (assessment.status === 'submitted' || completed) {
    return (
      <main>
        <h1>Online assessment</h1>
        <p role="status">Assessment submitted. Thank you for completing the assessment.</p>
      </main>
    );
  }

  const allQuestionsAnswered =
    assessment.questions.length > 0
    && assessment.questions.every((question) => Boolean(answers[question.id]));

  const submitAssessment = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!allQuestionsAnswered || submitting) return;

    setSubmitting(true);
    setSubmissionError('');
    try {
      await onSubmit({ ...answers });
      setCompleted(true);
    } catch (error) {
      setSubmissionError(error instanceof Error ? error.message : 'The assessment could not be submitted.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main>
      <h1>Online assessment</h1>
      <form onSubmit={(event) => { void submitAssessment(event); }}>
        {assessment.questions.map((question) => (
          <fieldset key={question.id}>
            <legend>{question.prompt}</legend>
            {question.choices.map((choice, index) => {
              const inputId = `${question.id}-choice-${index}`;
              return (
                <div key={inputId}>
                  <input
                    id={inputId}
                    type="radio"
                    name={question.id}
                    value={choice}
                    checked={answers[question.id] === choice}
                    disabled={submitting}
                    onChange={() => {
                      setAnswers((previous) => ({ ...previous, [question.id]: choice }));
                      setSubmissionError('');
                    }}
                  />
                  <label htmlFor={inputId}>{choice}</label>
                </div>
              );
            })}
          </fieldset>
        ))}
        {submissionError ? <p role="alert">{submissionError}</p> : null}
        <button type="submit" disabled={!allQuestionsAnswered || submitting}>
          {submitting ? 'Submitting...' : 'Submit assessment'}
        </button>
      </form>
    </main>
  );
}
