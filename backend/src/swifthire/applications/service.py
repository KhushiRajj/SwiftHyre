from __future__ import annotations

from typing import BinaryIO

from flask import current_app

from ..jobs.models import Job
from ..storage import build_file_storage
from ..storage.base import StorageError
from .models import Application, StoredCv


class ApplicationService:
    def __init__(self, storage=None, state_store=None) -> None:
        self._state_store = state_store
        stored = state_store.load('applications') if state_store else None
        self._storage = storage or build_file_storage(
            current_app.config,
            current_app.config.get('SWIFTHYRE_CV_UPLOAD_PATH', 'instance/private_uploads/cv'),
            prefix='cv/',
            legacy_objects=(stored or {}).get('files'),
        )
        self._applications_by_id: dict[str, Application] = {}
        self._applications_by_job: dict[str, list[Application]] = {}
        healed = False
        for item in (stored or {}).get('items', []):
            item['cv'] = StoredCv(**item['cv'])
            application = Application(**item)
            if (application.current_stage == 'rejected' or application.rejected_stage) and (
                application.status != 'rejected' or application.current_stage != 'rejected'
            ):
                application.status = 'rejected'
                application.current_stage = 'rejected'
                healed = True
            self._applications_by_id[application.id] = application
            self._applications_by_job.setdefault(application.job_id, []).append(application)
        if healed and self._state_store:
            self.save()

    def submit_application(self, job: Job, applicant_name: str, email: str, cv_file: BinaryIO, content_type: str, applicant_id: str | None = None) -> Application:
        if job is None or job.status != 'published':
            raise ValueError('job not found')

        trimmed_name = applicant_name.strip()
        trimmed_email = email.strip().lower()
        if not trimmed_name or not trimmed_email:
            raise ValueError('name and email are required')

        try:
            stored_cv = self._storage.save(cv_file, content_type)
        except StorageError:
            raise

        first_stage = job.stage_order[0] if job.stage_order else 'online_assessment'
        application = Application.create(job.id, trimmed_name, trimmed_email, StoredCv(**stored_cv.to_dict()), current_stage=first_stage, applicant_id=applicant_id)
        self._applications_by_id[application.id] = application
        self._applications_by_job.setdefault(job.id, []).append(application)
        try:
            self.save()
        except Exception:
            self._applications_by_id.pop(application.id, None)
            self._applications_by_job[job.id].remove(application)
            if not self._applications_by_job[job.id]:
                self._applications_by_job.pop(job.id)
            self._storage.delete(stored_cv.object_key)
            raise
        return application

    def get_by_id(self, application_id: str) -> Application | None:
        return self._applications_by_id.get(application_id)

    def list_all(self) -> list[Application]:
        return list(self._applications_by_id.values())

    def list_for_job(self, job_id: str) -> list[Application]:
        return list(self._applications_by_job.get(job_id, []))

    def list_for_applicant(self, applicant_id: str) -> list[Application]:
        return [item for item in self._applications_by_id.values() if item.applicant_id == applicant_id]

    def read_cv(self, application: Application) -> bytes | None:
        reader = getattr(self._storage, 'read', None)
        return reader(application.cv.object_key) if reader is not None else None

    def delete_for_job(self, job_id: str) -> list[str]:
        removed = self._applications_by_job.pop(job_id, [])
        if not removed:
            return []
        removed_ids = [item.id for item in removed]
        for item in removed:
            self._applications_by_id.pop(item.id, None)
            try:
                self._storage.delete(item.cv.object_key)
            except Exception:
                pass
        self.save()
        return removed_ids

    def save(self) -> None:
        if self._state_store:
            self._state_store.save('applications', self.persistence_payload())

    def persistence_payload(self) -> dict:
        return {
                'items': [
                    {**vars(application), 'cv': vars(application.cv)}
                    for application in self._applications_by_id.values()
                ],
            }


def get_application_service() -> ApplicationService:
    service = current_app.extensions.get('application_service')
    if service is None:
        service = ApplicationService(state_store=current_app.extensions.get('state_store'))
        current_app.extensions['application_service'] = service
    return service
