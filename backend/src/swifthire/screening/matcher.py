from __future__ import annotations

from dataclasses import dataclass

from .schemas import CriterionResult, MatchResult


@dataclass
class ResumeMatcher:
    provider: object | None = None

    def match(self, job_description: str, resume_text: str, screening_criteria: list[str] | None = None) -> MatchResult:
        criteria = [item.strip() for item in screening_criteria or [] if item.strip()]
        if self.provider is not None:
            try:
                output = self.provider.complete(job_description=job_description, resume_text=resume_text, screening_criteria=criteria)
                if not isinstance(output, dict):
                    raise ValueError('model response must be an object')
                score = output.get('score')
                summary = output.get('summary')
                criteria = output.get('criteria')
                if not isinstance(score, int) or not isinstance(summary, str) or not summary.strip() or not isinstance(criteria, list):
                    raise ValueError('model response is missing required fields')
                normalized_criteria = [CriterionResult(
                    name=item['name'], score=item['score'], evidence=item['evidence'], reason=item['reason'],
                ) for item in criteria if isinstance(item, dict)]
                if len(normalized_criteria) != len(criteria):
                    raise ValueError('model response contains invalid criteria')
                return MatchResult(score=score, criteria=normalized_criteria, summary=summary.strip(), status='ok')
            except Exception as error:
                reason = str(error).strip()
                summary = 'AI screening failed.'
                if reason:
                    summary = f'{summary} {reason}'
                return MatchResult(
                    score=None,
                    criteria=[],
                    summary=summary,
                    status='screening_failed',
                )

        job_terms = {token.strip('.,:;!?()[]{}"\'').lower() for token in job_description.split()}
        resume_terms = {token.strip('.,:;!?()[]{}"\'').lower() for token in resume_text.split()}
        job_terms = {term for term in job_terms if len(term) > 2 and term.isalpha()}
        matched_terms = job_terms & resume_terms
        if not job_terms:
            return MatchResult(score=0, criteria=[], summary='No relevant content found.', status='ok')

        score = min(100, round(len(matched_terms) / len(job_terms) * 100))
        criterion = CriterionResult(
            name='Keyword overlap',
            score=score,
            evidence=f"Matched job-description terms: {', '.join(sorted(matched_terms)) or 'none'}.",
            reason='This is a basic keyword comparison and should be reviewed alongside the full CV.',
        )
        summary = 'Strong keyword overlap.' if score >= 70 else 'Partial keyword overlap.' if score >= 35 else 'Low keyword overlap.'
        return MatchResult(score=score, criteria=[criterion], summary=summary, status='ok')
