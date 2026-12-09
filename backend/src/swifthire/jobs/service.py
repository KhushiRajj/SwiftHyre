from __future__ import annotations

import re
from typing import Dict, List

from flask import current_app

from ..service_cache import get_or_create_service
from .models import CV_SCREENING_STAGE, Job, normalize_stage_order

VALID_STATUSES = {'draft', 'published', 'closed'}


class JobService:
    def __init__(self, state_store=None) -> None:
        self._state_store = state_store
        self._jobs_by_id: Dict[str, Job] = {}
        self._jobs_by_slug: Dict[str, Job] = {}
        self._stage_migration_pending = False
        for item in (state_store.load('jobs') if state_store else None) or []:
            job = Job(**item)
            if normalize_stage_order(item.get('stage_order')) != item.get('stage_order'):
                self._stage_migration_pending = True
            self._jobs_by_id[job.id] = job
            self._jobs_by_slug[job.public_slug] = job

    def create_job(
        self,
        recruiter_id: str,
        title: str,
        description: str,
        status: str = 'draft',
        public_slug: str | None = None,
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
    ) -> Job:
        slug = public_slug or self._generate_slug(title)
        while slug in self._jobs_by_slug:
            slug = f"{slug}-{len(self._jobs_by_slug)}"

        job = Job.create(
            recruiter_id=recruiter_id,
            title=title,
            description=description,
            status=status if status in VALID_STATUSES else 'draft',
            public_slug=slug,
            stage_order=stage_order,
            recommendation_threshold=recommendation_threshold,
            screening_threshold=screening_threshold,
            screening_criteria=screening_criteria,
            coding_assessment_url=coding_assessment_url,
            company_name=company_name,
            company_website=company_website,
            company_linkedin=company_linkedin,
            openings_count=openings_count,
            application_deadline=application_deadline,
        )
        self._jobs_by_id[job.id] = job
        self._jobs_by_slug[job.public_slug] = job
        self._save()
        return job

    def list_for_recruiter(self, recruiter_id: str) -> List[Job]:
        return [job for job in self._jobs_by_id.values() if job.recruiter_id == recruiter_id]

    def list_public_jobs(self, today: str) -> List[Job]:
        return [job for job in self._jobs_by_id.values()
                if job.status == 'published' and (not job.application_deadline or job.application_deadline >= today)]

    def get_by_id(self, job_id: str) -> Job | None:
        return self._jobs_by_id.get(job_id)

    def get_by_slug(self, slug: str) -> Job | None:
        return self._jobs_by_slug.get(slug)

    def ensure_cv_screening_stage(self, application_service) -> None:
        jobs_changed = self._stage_migration_pending
        applications_changed = False
        for job in self._jobs_by_id.values():
            normalized = normalize_stage_order(job.stage_order)
            if normalized != job.stage_order:
                job.stage_order = normalized
                jobs_changed = True
            for application in application_service.list_for_job(job.id):
                if (application.current_stage == 'ai_interview'
                        and application.status not in {'accepted', 'rejected'}
                        and not application.rejected_stage):
                    legacy_order = normalize_stage_order([*job.stage_order, 'hr_round'])
                    job.stage_order = legacy_order
                    application.current_stage = 'hr_round'
                    application.status = 'hr_round_pending'
                    application.hr_round = {'status': 'not_started', 'questions': [], 'answers': []}
                    jobs_changed = True
                    applications_changed = True
                    continue
                if (
                    application.status not in {'accepted', 'rejected'}
                    and application.current_stage != 'rejected'
                    and not application.rejected_stage
                    and application.shortlist_email_status != 'sent'
                    and (not application.current_stage or application.current_stage not in job.stage_order)
                    and application.current_stage != CV_SCREENING_STAGE
                ):
                    application.current_stage = CV_SCREENING_STAGE
                    applications_changed = True
        if jobs_changed:
            self._save()
            self._stage_migration_pending = False
        if applications_changed:
            application_service.save()

    def delete_job(self, job_id: str, recruiter_id: str) -> bool:
        job = self.get_by_id(job_id)
        if job is None or job.recruiter_id != recruiter_id:
            raise ValueError('job not found or not owned by recruiter')
        from ..applications.service import get_application_service
        from ..assessments.service import get_assessment_service
        from ..coding.service import get_coding_service
        from ..workflow.service import get_workflow_service
        get_workflow_service().delete_for_job(job_id)
        get_assessment_service().delete_for_job(job_id)
        get_coding_service().delete_for_job(job_id)
        get_application_service().delete_for_job(job_id)

        self._jobs_by_id.pop(job_id, None)
        self._jobs_by_slug.pop(job.public_slug, None)
        self._save()
        return True

    def update_job(self, job_id: str, recruiter_id: str, **updates) -> Job:
        job = self.get_by_id(job_id)
        if job is None or job.recruiter_id != recruiter_id:
            raise ValueError('job not found or not owned by recruiter')

        if 'title' in updates:
            job.title = updates['title'].strip()
        if 'description' in updates:
            job.description = updates['description'].strip()
        if 'status' in updates:
            job.status = updates['status'] if updates['status'] in VALID_STATUSES else 'draft'
        if 'public_slug' in updates:
            new_slug = updates['public_slug'].strip()
            if new_slug:
                self._jobs_by_slug.pop(job.public_slug, None)
                job.public_slug = new_slug
                self._jobs_by_slug[job.public_slug] = job
        if 'stage_order' in updates:
            stage_order = updates['stage_order']
            if isinstance(stage_order, list) and stage_order:
                job.stage_order = normalize_stage_order(stage_order)
                from ..applications.service import get_application_service
                application_service = get_application_service()
                for application in application_service.list_for_job(job_id):
                    if application.status not in {'rejected', 'accepted'} and application.current_stage != 'rejected' and not application.rejected_stage and application.current_stage not in job.stage_order:
                        application.current_stage = job.stage_order[0]
                application_service.save()
        if 'recommendation_threshold' in updates:
            try:
                threshold = int(updates['recommendation_threshold'])
            except (TypeError, ValueError):
                threshold = 75
            job.recommendation_threshold = max(0, min(100, threshold))
        if 'screening_threshold' in updates:
            try:
                job.screening_threshold = max(0, min(100, int(updates['screening_threshold'])))
            except (TypeError, ValueError):
                raise ValueError('screening_threshold must be between 0 and 100')
        if 'screening_criteria' in updates:
            criteria = updates['screening_criteria']
            if not isinstance(criteria, list) or any(not isinstance(item, str) for item in criteria):
                raise ValueError('screening_criteria must be a list of strings')
            job.screening_criteria = [item.strip()[:200] for item in criteria if item.strip()][:20]
        if 'coding_assessment_url' in updates:
            job.coding_assessment_url = str(updates['coding_assessment_url']).strip()
        for field_name in ('company_name', 'company_website', 'company_linkedin', 'application_deadline'):
            if field_name in updates:
                setattr(job, field_name, str(updates[field_name]).strip())
        if 'openings_count' in updates:
            try:
                job.openings_count = max(1, int(updates['openings_count']))
            except (TypeError, ValueError):
                raise ValueError('openings_count must be a positive integer')

        self._save()
        return job

    def _save(self) -> None:
        if self._state_store:
            self._state_store.save('jobs', [job.to_dict() for job in self._jobs_by_id.values()])

    def _generate_slug(self, title: str) -> str:
        base = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
        if not base:
            base = 'job'
        return base


def get_job_service() -> JobService:
    return get_or_create_service('job_service', lambda: JobService(current_app.extensions.get('state_store')))
