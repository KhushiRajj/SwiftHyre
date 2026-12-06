from __future__ import annotations

from typing import Any

from flask import current_app

from ..applications.service import get_application_service
from ..assessments.service import get_assessment_service
from ..coding.models import CodingChallenge
from ..coding.service import CodingChallengeService, get_coding_service
from ..jobs.service import get_job_service
from ..jobs.models import CV_SCREENING_THRESHOLD
from ..interviews.service import get_interview_service
from ..workflow.service import get_workflow_service
from .schemas import ResultState


class ReportingService:
    def get_job_dashboard(self, job_id: str, recruiter_id: str) -> dict[str, Any] | None:
        job = get_job_service().get_by_id(job_id)
        if job is None or job.recruiter_id != recruiter_id:
            return None

        applications = get_application_service().list_for_job(job_id)
        assessment_service = get_assessment_service()
        coding_service = get_coding_service()
        workflow_service = get_workflow_service()
        interview_service = get_interview_service()
        coding_challenges = coding_service.list_for_job(job_id)
        counts_by_status: dict[str, int] = {}
        candidates: list[dict] = []
        for application in applications:
            is_rejected = (
                application.status == 'rejected'
                or application.current_stage == 'rejected'
                or bool(application.rejected_stage)
            )
            status = 'rejected' if is_rejected else application.status
            counts_by_status[status] = counts_by_status.get(status, 0) + 1

            stored_match = application.screening_result or {}
            match_result = {
                'state': 'completed' if stored_match.get('status') == 'ok' else 'failed' if stored_match.get('status') == 'screening_failed' else 'pending',
                'score': stored_match.get('score'),
                'criteria': stored_match.get('criteria', []),
                'summary': stored_match.get('summary'),
                'eligible': stored_match.get('eligible'),
                'method': stored_match.get('method'),
            }
            assessments = {
                assessment.stage: assessment
                for assessment in assessment_service.get_application_assessments(application.id)
            }
            online_assessment = assessments.get('online_assessment')
            if online_assessment is None:
                invitation_state = 'not_invited'
            elif online_assessment.status == 'pending_review':
                invitation_state = 'accepted'
            elif online_assessment.status == 'submitted' and online_assessment.score is not None:
                invitation_state = 'submitted'
            else:
                invitation_state = 'failed'
            assessment_invitation = {'state': invitation_state}
            if invitation_state == 'failed' and online_assessment and online_assessment.delivery_error:
                assessment_invitation['error'] = online_assessment.delivery_error

            stage_results: list[dict[str, Any]] = []
            for stage in job.stage_order:
                if stage == 'online_assessment':
                    assessment = assessments.get(stage)
                    if assessment is None:
                        result = self._empty_result(stage, 'pending')
                    elif assessment.status == 'submitted' and assessment.score is not None:
                        result = {
                            'stage_key': stage,
                            'state': 'completed',
                            'score': assessment.score,
                            'criteria': [],
                            'summary': 'Assessment submitted.',
                        }
                    elif assessment.status in {'not_sent', 'revoked'}:
                        result = self._empty_result(stage, 'unavailable')
                    elif assessment.status == 'pending_review':
                        result = self._empty_result(stage, 'pending')
                    else:
                        result = self._empty_result(stage, 'failed')
                elif stage in {'coding_assessment', 'coding_assessment_2'}:
                    results_by_stage = application.external_coding_results or {}
                    external_result = results_by_stage.get(stage) or (
                        application.external_coding_result if stage == 'coding_assessment' else None
                    )
                    if external_result:
                        result = {
                            'stage_key': stage, 'state': 'completed', 'score': external_result.get('score'),
                            'criteria': [], 'summary': external_result.get('summary') or 'External coding assessment result recorded.',
                        }
                    elif stage == 'coding_assessment':
                        result = self._coding_stage_result(coding_service, coding_challenges, application.id)
                    else:
                        result = self._empty_result(stage, 'pending')
                elif stage == 'ai_interview':
                    interviews = interview_service.list_for_application(application.id)
                    completed_interview = next((item for item in reversed(interviews) if item.status == 'completed'), None)
                    result = ({
                        'stage_key': stage, 'state': 'completed', 'score': (completed_interview.result or {}).get('score'),
                        'criteria': (completed_interview.result or {}).get('criteria', []),
                        'summary': (completed_interview.result or {}).get('summary'),
                    } if completed_interview else self._empty_result(stage, 'pending'))
                elif stage == 'hr_round':
                    hr_result = (application.hr_round or {}).get('result') or {}
                    result = ({
                        'stage_key': stage, 'state': 'completed', 'score': hr_result.get('score'),
                        'criteria': hr_result.get('criteria', []), 'summary': hr_result.get('summary'),
                    } if (application.hr_round or {}).get('status') == 'completed' else self._empty_result(stage, 'pending'))
                else:
                    result = self._empty_result(stage, 'not_configured')
                stage_results.append(result)

            decision_history = [
                {
                    'decision': decision.decision,
                    'expected_stage': decision.expected_stage,
                    'timestamp': decision.created_at,
                }
                for decision in workflow_service.list_decisions_for_application(application.id)
            ]

            current_stage = getattr(application, 'current_stage', None)
            available_actions = []
            if status != 'rejected' and current_stage in job.stage_order:
                current_stage_index = job.stage_order.index(current_stage)
                stage_ready = True
                if current_stage == 'online_assessment':
                    screening = application.screening_result or {}
                    screening_score = screening.get('score')
                    stage_ready = (
                        screening.get('status') == 'ok'
                        and screening.get('eligible') is True
                        and isinstance(screening_score, int)
                        and not isinstance(screening_score, bool)
                        and screening_score >= CV_SCREENING_THRESHOLD
                    )
                elif current_stage == 'coding_assessment':
                    external = (application.external_coding_results or {}).get('coding_assessment') or application.external_coding_result or {}
                    internal = self._coding_stage_result(coding_service, coding_challenges, application.id)
                    stage_ready = (
                        application.shortlist_email_status == 'sent'
                        and isinstance(external.get('score'), int) and not isinstance(external.get('score'), bool)
                        and external['score'] >= job.recommendation_threshold
                    ) or (
                        application.shortlist_email_status == 'sent'
                        and internal.get('state') == 'completed' and isinstance(internal.get('score'), int)
                        and internal['score'] >= job.recommendation_threshold
                    )
                elif current_stage == 'coding_assessment_2':
                    external = (application.external_coding_results or {}).get('coding_assessment_2') or {}
                    stage_ready = (
                        isinstance(external.get('score'), int)
                        and not isinstance(external.get('score'), bool)
                        and external['score'] >= job.recommendation_threshold
                    )
                elif current_stage == 'ai_interview':
                    stage_ready = any(item.status == 'completed' and int((item.result or {}).get('score', -1)) >= job.recommendation_threshold for item in interview_service.list_for_application(application.id))
                elif current_stage == 'hr_round':
                    stage_ready = (application.hr_round or {}).get('status') == 'completed'
                if current_stage_index + 1 < len(job.stage_order) and stage_ready:
                    available_actions.append({
                        'decision': 'advance',
                        'expected_stage': current_stage,
                    })
                elif current_stage in {'ai_interview', 'hr_round'} and stage_ready:
                    available_actions.append({
                        'decision': 'advance',
                        'expected_stage': current_stage,
                    })
                available_actions.append({
                    'decision': 'reject',
                    'expected_stage': current_stage,
                })
            notification_states = {stage: 'not_applicable' for stage in job.stage_order}
            if application.shortlist_email_status:
                notification_states['shortlist'] = application.shortlist_email_status
            if application.rejection_email_status:
                notification_states['rejection'] = application.rejection_email_status
            interviews = interview_service.list_for_application(application.id)
            if interviews:
                notification_states['ai_interview'] = 'sent' if any(item.status in {'pending', 'completed'} for item in interviews) else 'failed'

            candidates.append({
                'application_id': application.id,
                'candidate_name': application.applicant_name,
                'status': status,
                'current_stage': current_stage,
                'match_result': match_result,
                'stage_results': stage_results,
                'decision_history': decision_history,
                'available_actions': available_actions,
                'notification_states': notification_states,
                'assessment_invitation': assessment_invitation,
                'rejected_stage': application.rejected_stage,
                'rejection_email_status': application.rejection_email_status,
                'rejection_email_error': application.rejection_email_error,
            })

        counts = {
            'total': len(applications),
            'active': len(applications) - counts_by_status.get('rejected', 0),
            'rejected': counts_by_status.get('rejected', 0),
            'by_status': counts_by_status,
        }

        return {
            'job': {
                'id': job.id,
                'title': job.title,
                'status': job.status,
                'recommendation_threshold': job.recommendation_threshold,
                'screening_threshold': CV_SCREENING_THRESHOLD,
            },
            'counts': counts,
            'candidates': candidates,
        }

    @staticmethod
    def _empty_result(stage_key: str, state: ResultState) -> dict[str, Any]:
        return {
            'stage_key': stage_key,
            'state': state,
            'score': None,
            'criteria': [],
            'summary': None,
        }

    @classmethod
    def _coding_stage_result(
        cls,
        coding_service: CodingChallengeService,
        challenges: list[CodingChallenge],
        application_id: str,
    ) -> dict[str, Any]:
        if not challenges:
            return cls._empty_result('coding_assessment', 'not_configured')

        submissions = [
            coding_service.get_submission_for_application(challenge.id, application_id)
            for challenge in challenges
        ]
        result_states: list[ResultState] = []
        criteria: list[dict[str, Any]] = []
        scores: list[int] = []
        for challenge, submission in zip(challenges, submissions):
            if submission is None:
                result_states.append('pending')
                continue
            if submission.status in {'completed', 'partial'} and submission.score_percentage is not None:
                result_states.append('completed')
                scores.append(submission.score_percentage)
                criteria.append({
                    'name': challenge.title,
                    'score': submission.score_percentage,
                    'evidence': 'Automated test cases completed.',
                })
            elif submission.status == 'processing':
                result_states.append('pending')
            elif submission.status in {'unavailable', 'timeout'}:
                result_states.append('unavailable')
            elif submission.status == 'invalid':
                result_states.append('failed')
            else:
                result_states.append('failed')

        if 'unavailable' in result_states:
            state = 'unavailable'
        elif 'failed' in result_states:
            state = 'failed'
        elif 'pending' in result_states:
            state = 'pending'
        else:
            state = 'completed'

        score = round(sum(scores) / len(challenges)) if state == 'completed' else None
        summary = None
        if state == 'completed':
            summary = f'Average score across {len(challenges)} coding challenge(s).'
        elif state == 'pending':
            summary = 'Waiting for coding challenge submissions.'
        elif state == 'unavailable':
            summary = 'A coding challenge could not be scored.'
        elif state == 'failed':
            summary = 'A coding challenge result is invalid.'

        return {
            'stage_key': 'coding_assessment',
            'state': state,
            'score': score,
            'criteria': criteria,
            'summary': summary,
        }


def get_reporting_service() -> ReportingService:
    service = current_app.extensions.get('reporting_service')
    if service is None:
        service = ReportingService()
        current_app.extensions['reporting_service'] = service
    return service
