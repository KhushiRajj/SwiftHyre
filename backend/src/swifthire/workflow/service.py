from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

from flask import current_app

from ..applications.service import get_application_service
from ..jobs.service import get_job_service
from ..jobs.models import CV_SCREENING_THRESHOLD
from .models import ApplicationDecision
from ..notifications.base import SendResult

LOGGER = logging.getLogger(__name__)


def send_rejection_email(application, job, retry: bool = False) -> SendResult:
    """Send an automated rejection notice and update application tracking fields."""
    email_sender = current_app.extensions.get('email_sender') if current_app else None
    if email_sender is None:
        result = SendResult(status='failed', error='email sender is not configured')
    else:
        company = job.company_name.strip() if getattr(job, 'company_name', '') else 'SwiftHyre'
        subject = f'Update on your application for {job.title}'
        body = (
            f'Hi {application.applicant_name},\n\n'
            f'Thank you for taking the time to apply for {job.title} at {company}.\n\n'
            f'After careful review, we will not be moving forward with your application at this stage. '
            f'We appreciate your interest in {company} and wish you every success in your job search.\n\n'
            f'Best regards,\nSwiftHyre Recruiting Team'
        )
        key = (
            f'rejection:{application.id}:{datetime.now(timezone.utc).isoformat()}'
            if retry
            else f'rejection:{application.id}'
        )
        try:
            result = email_sender.send(application.email, subject, body, key)
        except Exception as exc:
            LOGGER.warning('Rejection email send failed for application=%s: %s', application.id, type(exc).__name__)
            result = SendResult(status='failed', error='Rejection email could not be sent.')

    application.rejection_email_status = result.status
    application.rejection_email_error = result.error
    if result.status == 'sent':
        application.rejection_email_sent_at = datetime.now(timezone.utc).isoformat()
        application.rejection_email_error = None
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

        if normalized == 'advance' and current_stage == 'online_assessment':
            screening = application.screening_result or {}
            score = screening.get('score')
            if not screening.get('eligible') or not isinstance(score, int) or isinstance(score, bool) or score < CV_SCREENING_THRESHOLD:
                raise TransitionConflict(f'candidate must score at least {CV_SCREENING_THRESHOLD}% in CV screening before coding round 1')

        if normalized == 'advance' and current_stage == 'coding_assessment':
            coding = (application.external_coding_results or {}).get('coding_assessment') or application.external_coding_result or {}
            screening = application.screening_result or {}
            if not screening.get('eligible') or application.shortlist_email_status != 'sent':
                raise TransitionConflict('candidate must pass CV screening and receive the coding round 1 invitation before coding review')
            # Skip coding score validation if this is a recommendation (recommendation_score < threshold)
            is_recommendation = recommendation_score is not None and recommendation_score < int(job.recommendation_threshold)
            if not is_recommendation:
                external_pass = isinstance(coding.get('score'), int) and not isinstance(coding.get('score'), bool) and coding['score'] >= job.recommendation_threshold
                internal_pass = False
                if not external_pass:
                    from ..coding.service import get_coding_service
                    coding_service = get_coding_service()
                    challenges = coding_service.list_for_job(job_id)
                    submissions = [coding_service.get_submission_for_application(challenge.id, application_id) for challenge in challenges]
                    scores = [item.score_percentage for item in submissions if item and item.status in {'completed', 'partial'} and item.score_percentage is not None]
                    internal_pass = bool(challenges) and len(scores) == len(challenges) and round(sum(scores) / len(challenges)) >= job.recommendation_threshold
                if not external_pass and not internal_pass:
                    raise TransitionConflict('external coding score does not meet the job threshold')
        if normalized == 'advance' and current_stage == 'coding_assessment_2':
            coding = (application.external_coding_results or {}).get('coding_assessment_2') or {}
            external_pass = isinstance(coding.get('score'), int) and not isinstance(coding.get('score'), bool) and coding['score'] >= job.recommendation_threshold
            if not external_pass:
                raise TransitionConflict('external coding round 2 score does not meet the job threshold')
        if normalized == 'advance' and current_stage == 'ai_interview':
            from ..interviews.service import get_interview_service
            completed = [item for item in get_interview_service().list_for_application(application_id) if item.status == 'completed']
            if not completed or not isinstance((completed[-1].result or {}).get('score'), int) or completed[-1].result['score'] < job.recommendation_threshold:
                raise TransitionConflict('AI interview score does not meet the job threshold')

        if normalized == 'advance' and current_stage == 'hr_round':
            if (application.hr_round or {}).get('status') != 'completed':
                raise TransitionConflict('complete the recruiter-led HR round before advancing')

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
