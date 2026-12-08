from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from urllib.parse import quote

from flask import current_app

from ..applications.service import get_application_service
from ..screening import ExtractionError, ResumeExtractor
from ..ai.cloud_provider import CloudModelProvider
from ..notifications.branding import send_branded_email


def _model() -> CloudModelProvider:
    return CloudModelProvider(
        endpoint=current_app.config.get('SWIFTHYRE_MODEL_ENDPOINT'),
        api_key=current_app.config.get('SWIFTHYRE_MODEL_API_KEY'),
        model=current_app.config.get('SWIFTHYRE_MODEL_NAME'),
    )


def _resume_text(application) -> str:
    if application.resume_extracted_text:
        return application.resume_extracted_text
    cv = get_application_service().read_cv(application)
    if cv is None:
        raise ExtractionError('candidate CV is unavailable')
    return ResumeExtractor().extract(cv)


def prepare_questions(job, application) -> dict:
    provider = _model()
    if not provider.configured:
        raise RuntimeError('HR interview assistance requires a configured model provider.')
    raw = provider.complete(job_description=job.description, resume_text=_resume_text(application), task='hr_round_questions')
    questions = raw.get('questions') if isinstance(raw, dict) else None
    if not isinstance(questions, list) or not 3 <= len(questions) <= 5:
        raise RuntimeError('Model returned an invalid HR interview kit.')
    clean = []
    for item in questions:
        if not isinstance(item, dict):
            raise RuntimeError('Model returned an invalid HR interview kit.')
        question, competency = item.get('question'), item.get('competency')
        if not isinstance(question, str) or not question.strip() or not isinstance(competency, str) or not competency.strip():
            raise RuntimeError('Model returned an invalid HR interview kit.')
        clean.append({'question': question.strip()[:1000], 'competency': competency.strip()[:120]})
    return {
        'status': 'prepared', 'questions': clean, 'answers': [],
        'prepared_at': datetime.now(timezone.utc).isoformat(), 'result': None,
    }


def send_hr_invitation(job, application, round_data: dict) -> dict:
    token = token_urlsafe(32)
    now = datetime.now(timezone.utc)
    invitation = {
        'token_digest': sha256(token.encode('utf-8')).hexdigest(),
        'status': 'pending',
        'sent_at': now.isoformat(),
        'expires_at': (now + timedelta(days=7)).isoformat(),
        'error': None,
    }
    url = f"{current_app.config['FRONTEND_BASE_URL'].rstrip('/')}/hr-interviews/{quote(token, safe='')}"
    try:
        company = job.company_name.strip() if getattr(job, 'company_name', '') else 'SwiftHyre'
        result = send_branded_email(
            current_app.extensions['email_sender'], application.email,
            f'HR interview invitation for {job.title} | SwiftHyre',
            f"hr-round:{application.id}:{invitation['token_digest']}",
            recipient_name=application.applicant_name,
            heading='You are invited to an HR interview',
            paragraphs=[
                f'You have progressed to the HR interview stage for the {job.title} position at {company}.',
                'The interview takes place online and includes a short set of role-related questions. You can review the questions before you begin. Your microphone is used only after you provide consent on the interview page.',
                'Please complete the interview within seven days. The hiring team will review your responses as part of the selection process.',
            ],
            company_name=company, category='HR interview',
            action_label='Review invitation and start', action_url=url,
            details=[('Position', job.title), ('Invitation expires', 'In 7 days')],
        )
    except Exception:
        result = None
    invitation['status'] = 'sent' if result and result.status == 'sent' else 'failed'
    invitation['error'] = None if invitation['status'] == 'sent' else (getattr(result, 'error', None) or 'HR interview email could not be sent.')
    round_data['invitation'] = invitation
    round_data['status'] = 'invited' if invitation['status'] == 'sent' else 'invite_failed'
    return round_data


def prepare_and_invite_hr_round(job, application) -> dict:
    round_data = application.hr_round or {}
    if round_data.get('status') == 'invited' and (round_data.get('invitation') or {}).get('status') == 'sent':
        return {'status': 'sent'}
    if not round_data.get('questions'):
        try:
            round_data = prepare_questions(job, application)
        except (ExtractionError, RuntimeError, ValueError) as exc:
            application.hr_round = {'status': 'prepare_failed', 'error': str(exc), 'questions': [], 'answers': []}
            get_application_service().save()
            return {'status': 'prepare_failed', 'error': str(exc)}
    round_data = send_hr_invitation(job, application, round_data)
    application.hr_round = round_data
    get_application_service().save()
    return {'status': round_data['invitation']['status'], 'error': round_data['invitation']['error']}


def process_coding_round_2_result(application, job) -> dict | None:
    """Record the threshold outcome and start HR or rejection notification."""
    if application.current_stage != 'coding_assessment_2':
        return None
    result = (application.external_coding_results or {}).get('coding_assessment_2') or {}
    score = result.get('score')
    if isinstance(score, bool) or not isinstance(score, int):
        return None

    from ..workflow.service import get_workflow_service

    decision = 'advance' if score >= job.recommendation_threshold else 'reject'
    decision_key = f"coding-round-2-outcome:{application.id}:{result.get('recorded_at', score)}"
    get_workflow_service().decide(
        job_id=job.id,
        application_id=application.id,
        recruiter_id=job.recruiter_id,
        decision=decision,
        expected_stage='coding_assessment_2',
        idempotency_key=decision_key,
    )
    if decision == 'reject':
        return {'status': 'rejected', 'rejection_email_status': application.rejection_email_status}
    invitation = prepare_and_invite_hr_round(job, application)
    return {'status': 'hr_round', 'invitation_status': invitation['status'], 'error': invitation.get('error')}
