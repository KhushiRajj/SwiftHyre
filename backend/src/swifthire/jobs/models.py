from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4

DEFAULT_STAGE_ORDER = ['online_assessment', 'coding_assessment']
CV_SCREENING_THRESHOLD = 75
CV_SCREENING_STAGE = 'online_assessment'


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
    coding_assessment_url: str = ''
    company_name: str = ''
    company_website: str = ''
    company_linkedin: str = ''
    openings_count: int = 1
    application_deadline: str = ''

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
        coding_assessment_url: str = '',
        company_name: str = '',
        company_website: str = '',
        company_linkedin: str = '',
        openings_count: int = 1,
        application_deadline: str = '',
    ) -> 'Job':
        ordered_stages = [str(stage).strip() for stage in (stage_order or DEFAULT_STAGE_ORDER) if str(stage).strip() and str(stage).strip() != CV_SCREENING_STAGE]
        ordered_stages.insert(0, CV_SCREENING_STAGE)
        normalized_threshold = 60
        if recommendation_threshold is not None:
            try:
                normalized_threshold = int(recommendation_threshold)
            except (TypeError, ValueError):
                normalized_threshold = 60
        if not 0 <= normalized_threshold <= 100:
            normalized_threshold = 60

        return cls(
            id=str(uuid4()),
            recruiter_id=recruiter_id,
            title=title.strip(),
            description=description.strip(),
            status=status,
            public_slug=public_slug,
            stage_order=ordered_stages,
            recommendation_threshold=normalized_threshold,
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
            'coding_assessment_url': self.coding_assessment_url,
            'company_name': self.company_name,
            'company_website': self.company_website,
            'company_linkedin': self.company_linkedin,
            'openings_count': self.openings_count,
            'application_deadline': self.application_deadline,
        }
