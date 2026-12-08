from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

from flask import current_app

from ..applications.service import get_application_service
from ..jobs.service import get_job_service
from .models import ApplicationDecision
from ..notifications.base import SendResult
from ..notifications.branding import send_branded_email

LOGGER = logging.getLogger(__name__)


def send_rejection_email(application, job, retry: bool = False) -> SendResult:
    """Send an automated rejection notice and update application tracking fields."""
    email_sender = current_app.extensions.get('email_sender') if current_app else None
    if email_sender is None:
        result = SendResult(status='failed', error='email sender is not configured')
    else:
        company = job.company_name.strip() if getattr(job, 'company_name', '') else 'SwiftHyre'
        subject = f'Update on your application for {job.title}'
        paragraphs = [
            f'Thank you for taking the time to apply for {job.title} at {company} and for your interest in joining the team.',
            'After careful consideration, we have decided not to move forward with your application at this stage. We recognize the time and effort involved in the process and sincerely appreciate your interest.',
            'We wish you success in your job search and future opportunities.',
        ]
        key = (
            f'rejection:{application.id}:{datetime.now(timezone.utc).isoformat()}'
            if retry
            else f'rejection:{application.id}'
        )
        try:
            result = send_branded_email(
                email_sender, application.email, subject, key,
                recipient_name=application.applicant_name,
                heading='An update on your application', paragraphs=paragraphs,
                company_name=company, category='Application update',
            )
        except Exception as exc:
            LOGGER.warning('Rejection email send failed for application=%s: %s', application.id, type(exc).__name__)
            result = SendResult(status='failed', error='Rejection email could not be sent.')

    application.rejection_email_status = result.status
    application.rejection_email_error = result.error
    if result.status == 'sent':
        application.rejection_email_sent_at = datetime.now(timezone.utc).isoformat()
        application.rejection_email_error = None
    return result


def send_acceptance_email(application, job, retry: bool = False) -> SendResult:
    """Send the recruiter's accepted outcome and track delivery for retry."""
    email_sender = current_app.extensions.get('email_sender') if current_app else None
    if email_sender is None:
        result = SendResult(status='failed', error='email sender is not configured')
    else:
        company = job.company_name.strip() if getattr(job, 'company_name', '') else 'SwiftHyre'
        subject = f'Offer update for {job.title} at {company}'
        paragraphs = [
            f'We are pleased to inform you that you have been selected for the {job.title} position at {company}.',
            'A member of the hiring team will contact you shortly to discuss the next steps and any details needed to move forward.',
            'Congratulations, and thank you for your interest in joining the team.',
        ]
        key = f'acceptance:{application.id}:{datetime.now(timezone.utc).isoformat()}' if retry else f'acceptance:{application.id}'
        try:
            result = send_branded_email(
                email_sender, application.email, subject, key,
                recipient_name=application.applicant_name,
                heading='Congratulations on your selection', paragraphs=paragraphs,
                company_name=company, category='Selection update',
            )
        except Exception as exc:
            LOGGER.warning('Acceptance email send failed for application=%s: %s', application.id, type(exc).__name__)
            result = SendResult(status='failed', error='Acceptance email could not be sent.')
    application.acceptance_email_status = result.status
    application.acceptance_email_error = result.error
    if result.status == 'sent':
        application.acceptance_email_sent_at = datetime.now(timezone.utc).isoformat()
        application.acceptance_email_error = None
    return result

VALID_DECISIONS = {'advance', 'reject'}
DEFAULT_STAGE_ORDER = ['online_assessment', 'coding_assessment']


class TransitionConflict(ValueError):
    pass


class WorkflowService:
    def __init__(self, state_store=None) -> None:
        self._state_store = state_store
        self._decisions_by_id: dict[str, ApplicationDecision] = {}
        self._decision_keys_by_application: dict[str, dict[str, ApplicationDecision]] = {}
        for item in (state_store.load('decisions') if state_store else None) or []:
            decision = ApplicationDecision(**item)
            self._decisions_by_id[decision.id] = decision
            if decision.idempotency_key:
                key = f'{decision.job_id}:{decision.application_id}'
                self._decision_keys_by_application.setdefault(key, {})[decision.idempotency_key] = decision

    def list_decisions_for_application(self, application_id: str) -> list[ApplicationDecision]:
        decisions = [
            decision
            for decision in self._decisions_by_id.values()
            if decision.application_id == application_id
        ]
        return sorted(decisions, key=lambda decision: (decision.created_at, decision.id))

    def get_existing_decision(self, job_id: str, application_id: str, idempotency_key: str | None) -> ApplicationDecision | None:
        if not idempotency_key:
            return None
        return self._decision_keys_by_application.get(f'{job_id}:{application_id}', {}).get(idempotency_key)

    def decide(
        self,
        job_id: str,
        application_id: str,
        recruiter_id: str,
        decision: str,
        expected_stage: str,
        idempotency_key: str | None = None,
        recommendation_score: int | None = None,
    ) -> ApplicationDecision:
        job = get_job_service().get_by_id(job_id)
        if job is None:
            raise LookupError('job not found')
        if job.recruiter_id != recruiter_id:
            raise PermissionError('forbidden')

        application = get_application_service().get_by_id(application_id)
        if application is None or application.job_id != job_id:
            raise LookupError('application not found')

        normalized = (decision or '').strip().lower()
        if normalized not in VALID_DECISIONS:
            raise ValueError('decision must be advance or reject')

        if expected_stage not in job.stage_order:
            raise TransitionConflict('invalid stage transition')

        if idempotency_key:
            key_map = self._decision_keys_by_application.setdefault(f'{job_id}:{application_id}', {})
            existing = key_map.get(idempotency_key)
            if existing is not None:
                return existing

        if getattr(application, 'status', None) in {'rejected', 'accepted'}:
            raise TransitionConflict('application has already been decided')

        current_stage = getattr(application, 'current_stage', job.stage_order[0])
        if current_stage != expected_stage:
            raise TransitionConflict('expected stage does not match current stage')

        threshold = int(job.recommendation_threshold)
        status = 'decision'
        if recommendation_score is not None and recommendation_score < threshold:
            status = 'recommendation'

        decision_obj = ApplicationDecision.create(
            application_id=application_id,
            job_id=job_id,
            recruiter_id=recruiter_id,
            decision=normalized,
            expected_stage=expected_stage,
            status=status,
            recommendation_score=recommendation_score,
            idempotency_key=idempotency_key,
        )

        self._decisions_by_id[decision_obj.id] = decision_obj
        if idempotency_key:
            self._decision_keys_by_application[f'{job_id}:{application_id}'][idempotency_key] = decision_obj

        if normalized == 'reject':
            application.status = 'rejected'
            application.rejected_stage = current_stage
            application.current_stage = 'rejected'
            send_rejection_email(application, job)
        else:
            current_stage_index = job.stage_order.index(expected_stage)
            if current_stage_index + 1 < len(job.stage_order):
                application.current_stage = job.stage_order[current_stage_index + 1]
            else:
                application.status = 'accepted'
                send_acceptance_email(application, job)

        application_service = get_application_service()
        if self._state_store is not None:
            self._state_store.save_many({
                'applications': application_service.persistence_payload(),
                'decisions': self._decision_payload(),
            })
        else:
            application_service.save()
            self._save()

        return decision_obj

    def delete_for_job(self, job_id: str) -> None:
        remove_ids = [item.id for item in self._decisions_by_id.values() if item.job_id == job_id]
        if not remove_ids:
            return
        for decision_id in remove_ids:
            self._decisions_by_id.pop(decision_id, None)
        prefix = f'{job_id}:'
        for key in [k for k in self._decision_keys_by_application if k.startswith(prefix)]:
            self._decision_keys_by_application.pop(key, None)
        self._save()

    def _save(self) -> None:
        if self._state_store:
            self._state_store.save('decisions', self._decision_payload())

    def _decision_payload(self) -> list[dict]:
        return [vars(item) for item in self._decisions_by_id.values()]


def get_workflow_service() -> WorkflowService:
    service = current_app.extensions.get('workflow_service')
    if service is None:
        service = WorkflowService(current_app.extensions.get('state_store'))
        current_app.extensions['workflow_service'] = service
    return service
