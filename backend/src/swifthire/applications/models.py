from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4


@dataclass
class StoredCv:
    object_key: str
    content_type: str
    size_bytes: int

    def to_dict(self) -> dict:
        return {
            'object_key': self.object_key,
            'content_type': self.content_type,
            'size_bytes': self.size_bytes,
        }


@dataclass
class Application:
    id: str
    job_id: str
    applicant_name: str
    email: str
    cv: StoredCv
    status: str
    created_at: str
    current_stage: str = 'online_assessment'
    applicant_id: str | None = None
    screening_result: dict | None = None
    shortlist_email_status: str | None = None
    eligibility_email_status: str | None = None
    eligibility_email_sent_at: str | None = None
    rejected_stage: str | None = None
    rejection_email_status: str | None = None
    rejection_email_sent_at: str | None = None
    rejection_email_error: str | None = None
    acceptance_email_status: str | None = None
    acceptance_email_sent_at: str | None = None
    acceptance_email_error: str | None = None
    external_coding_result: dict | None = None
    resume_extracted_text: str | None = None
    resume_extraction_error: str | None = None
    hr_round: dict | None = None
    coding_assessment_config: dict | None = None
    coding_assessment_configs: dict | None = None
    playlogix_assessment: dict | None = None
    playlogix_assessments: dict | None = None
    external_coding_results: dict | None = None

    @classmethod
    def create(cls, job_id: str, applicant_name: str, email: str, cv: StoredCv, current_stage: str = 'online_assessment', applicant_id: str | None = None) -> 'Application':
        return cls(
            id=str(uuid4()),
            job_id=job_id,
            applicant_name=applicant_name.strip(),
            email=email.strip().lower(),
            cv=cv,
            status='pending',
            created_at=datetime.now(timezone.utc).isoformat(),
            current_stage=current_stage,
            applicant_id=applicant_id,
        )

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'job_id': self.job_id,
            'applicant_name': self.applicant_name,
            'email': self.email,
            'cv': self.cv.to_dict(),
            'status': self.status,
            'current_stage': self.current_stage,
            'created_at': self.created_at,
        }
