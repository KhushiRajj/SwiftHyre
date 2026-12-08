from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4

DEFAULT_STAGE_ORDER = ['online_assessment', 'coding_assessment', 'coding_assessment_2', 'hr_round']
CV_SCREENING_THRESHOLD = 75
CV_SCREENING_STAGE = 'online_assessment'
REMOVED_STAGE = 'ai_interview'


def normalize_stage_order(stages: list[str] | None) -> list[str]:
    requested = DEFAULT_STAGE_ORDER if stages is None else stages
    ordered = []
    for stage in requested:
        value = str(stage).strip()
        if value and value not in {CV_SCREENING_STAGE, REMOVED_STAGE} and value not in ordered:
            ordered.append(value)
    if 'coding_assessment_2' in ordered:
        ordered = [stage for stage in ordered if stage != 'hr_round']
        coding_2_index = ordered.index('coding_assessment_2')
        ordered.insert(coding_2_index + 1, 'hr_round')
    return [CV_SCREENING_STAGE, *ordered]


@dataclass
class Job:
    id: str
    recruiter_id: str
    title: str
    description: str
    status: str
    public_slug: str
    stage_order: list[str] = field(default_factory=lambda: DEFAULT_STAGE_ORDER.copy())
    recommendation_threshold: int = 60
    screening_threshold: int = 75
    screening_criteria: list[str] = field(default_factory=list)
    coding_assessment_url: str = ''
    company_name: str = ''
    company_website: str = ''
    company_linkedin: str = ''
    openings_count: int = 1
    application_deadline: str = ''

    def __post_init__(self) -> None:
        self.stage_order = normalize_stage_order(self.stage_order)

    @classmethod
    def create(
        cls,
        recruiter_id: str,
        title: str,
        description: str,
        status: str,
        public_slug: str,
        stage_order: list[str] | None = None,
        recommendation_threshold: int | None = None,
        screening_threshold: int | None = None,
        screening_criteria: list[str] | None = None,
        coding_assessment_url: str = '',
        company_name: str = '',
        company_website: str = '',
        company_linkedin: str = '',
        openings_count: int = 1,
        application_deadline: str = '',
    ) -> 'Job':
        ordered_stages = normalize_stage_order(stage_order)
        normalized_threshold = 60
        if recommendation_threshold is not None:
            try:
                normalized_threshold = int(recommendation_threshold)
            except (TypeError, ValueError):
                normalized_threshold = 60
        if not 0 <= normalized_threshold <= 100:
            normalized_threshold = 60
        try:
            normalized_screening_threshold = max(0, min(100, int(screening_threshold if screening_threshold is not None else CV_SCREENING_THRESHOLD)))
        except (TypeError, ValueError):
            normalized_screening_threshold = CV_SCREENING_THRESHOLD
        normalized_criteria = [str(item).strip()[:200] for item in (screening_criteria or []) if str(item).strip()][:20]

        return cls(
            id=str(uuid4()),
            recruiter_id=recruiter_id,
            title=title.strip(),
            description=description.strip(),
            status=status,
            public_slug=public_slug,
            stage_order=ordered_stages,
            recommendation_threshold=normalized_threshold,
            screening_threshold=normalized_screening_threshold,
            screening_criteria=normalized_criteria,
            coding_assessment_url=coding_assessment_url.strip(),
            company_name=company_name.strip(),
            company_website=company_website.strip(),
            company_linkedin=company_linkedin.strip(),
            openings_count=max(1, int(openings_count)),
            application_deadline=application_deadline.strip(),
        )

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'recruiter_id': self.recruiter_id,
            'title': self.title,
            'description': self.description,
            'status': self.status,
            'public_slug': self.public_slug,
            'stage_order': list(self.stage_order),
            'recommendation_threshold': self.recommendation_threshold,
            'screening_threshold': self.screening_threshold,
            'screening_criteria': list(self.screening_criteria),
            'coding_assessment_url': self.coding_assessment_url,
            'company_name': self.company_name,
            'company_website': self.company_website,
            'company_linkedin': self.company_linkedin,
            'openings_count': self.openings_count,
            'application_deadline': self.application_deadline,
        }
