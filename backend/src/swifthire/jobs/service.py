from __future__ import annotations

import re
from typing import Dict, List

from flask import current_app

from .models import CV_SCREENING_STAGE, Job

VALID_STATUSES = {'draft', 'published', 'closed'}


class JobService:
    def __init__(self, state_store=None) -> None:
        self._state_store = state_store
        self._jobs_by_id: Dict[str, Job] = {}
        self._jobs_by_slug: Dict[str, Job] = {}
        for item in (state_store.load('jobs') if state_store else None) or []:
            job = Job(**item)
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
        jobs_changed = False
        applications_changed = False
        for job in self._jobs_by_id.values():
            normalized = [stage for stage in job.stage_order if stage != CV_SCREENING_STAGE]
            normalized.insert(0, CV_SCREENING_STAGE)
            if normalized != job.stage_order:
                job.stage_order = normalized
                jobs_changed = True
            for application in application_service.list_for_job(job.id):
                if application.status not in {'accepted', 'rejected'} and application.current_stage != 'rejected' and not application.rejected_stage and application.shortlist_email_status != 'sent' and application.current_stage != CV_SCREENING_STAGE:
                    application.current_stage = CV_SCREENING_STAGE
                    applications_changed = True
        if jobs_changed:
            self._save()
        if applications_changed:
            application_service.save()

    def delete_job(self, job_id: str, recruiter_id: str) -> bool:
        job = self.get_by_id(job_id)
        if job is None or job.recruiter_id != recruiter_id:
            raise ValueError('job not found or not owned by recruiter')
        from ..applications.service import get_application_service
        from ..assessments.service import get_assessment_service
        from ..coding.service import get_coding_service
        from ..interviews.service import get_interview_service
        from ..workflow.service import get_workflow_service
        get_workflow_service().delete_for_job(job_id)
        get_assessment_service().delete_for_job(job_id)
        get_coding_service().delete_for_job(job_id)
        get_interview_service().delete_for_job(job_id)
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
                ordered = [str(stage).strip() for stage in stage_order if str(stage).strip() and str(stage).strip() != CV_SCREENING_STAGE]
                job.stage_order = [CV_SCREENING_STAGE, *ordered]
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
    service = current_app.extensions.get('job_service')
    if service is None:
        service = JobService(current_app.extensions.get('state_store'))
        current_app.extensions['job_service'] = service
    return service
