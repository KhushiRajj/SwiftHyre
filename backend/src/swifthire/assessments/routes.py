from __future__ import annotations

from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request, session

from ..applications.service import get_application_service
from ..jobs.service import get_job_service
from ..notifications.base import EmailSender, SendResult
from ..notifications.branding import send_branded_email
from .service import get_assessment_service

assessments_bp = Blueprint('assessments', __name__, url_prefix='/api')


@assessments_bp.get('/assessments/<token>')
def get_assessment(token: str):
    service = get_assessment_service()
    assessment = service.get_by_token(token)
    if assessment is None:
        return jsonify({'error': 'assessment not found'}), 404
    if assessment.status == 'submitted' and assessment.used_token:
        return jsonify({'status': 'submitted'}), 200
    if assessment.status == 'pending_review':
        return jsonify({'status': 'pending_review', 'questions': [question.to_dict(include_answer=False) for question in assessment.questions]}), 200
    return jsonify({'error': 'assessment not found'}), 404


@assessments_bp.post('/assessments/<token>/submit')
def submit_assessment(token: str):
    service = get_assessment_service()
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('answers'), dict):
        return jsonify({'error': 'answers must be an object'}), 400
    try:
        updated = service.submit_answers(token, data['answers'])
    except LookupError:
        return jsonify({'error': 'assessment not found'}), 404
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    return jsonify({'status': 'submitted', 'score': updated.score})


@assessments_bp.post('/recruiter/jobs/<job_id>/applications/<application_id>/invite')
def invite_application(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401

    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({'error': 'invalid invitation request'}), 400
    stage = payload.get('stage', 'online_assessment')
    if (
        stage not in {'online_assessment', 'coding_assessment'}
        or stage not in job.stage_order
        or getattr(application, 'current_stage', None) != stage
        or application.status == 'rejected'
    ):
        return jsonify({'error': 'application is not eligible for an online assessment'}), 409

    service = get_assessment_service()
    try:
        assessment = service.create_invitation(application_id, job_id, stage)
    except ValueError:
        return jsonify({'error': 'an active or completed assessment already exists'}), 409

    if stage == 'coding_assessment':
        candidate_path = f"/jobs/{quote(job.public_slug, safe='')}/coding-challenges?token={quote(assessment.token, safe='')}"
    else:
        candidate_path = f"/assessments/{quote(assessment.token, safe='')}"
    candidate_url = f"{current_app.config['FRONTEND_BASE_URL'].rstrip('/')}{candidate_path}"
    sender: EmailSender = current_app.extensions['email_sender']
    company = job.company_name.strip() if getattr(job, 'company_name', '') else 'SwiftHyre'
    round_label = 'Coding assessment' if stage == 'coding_assessment' else 'Online assessment'
    result: SendResult = send_branded_email(
        sender, application.email, f'{round_label} invitation for {job.title} | SwiftHyre', assessment.token,
        recipient_name=application.applicant_name,
        heading=f'Your {round_label.lower()} is ready',
        paragraphs=[
            f'You are invited to complete the {round_label.lower()} for the {job.title} position at {company}.',
            'Please use the secure link below to access your assessment. If you have any difficulty opening it, contact the hiring team.',
        ],
        company_name=company, category=round_label,
        action_label='Open assessment', action_url=candidate_url,
        details=[('Position', job.title), ('Assessment', round_label)],
    )
    if result.status == 'sent':
        status = 'sent'
    else:
        status = 'failed'
        assessment.status = 'not_sent'
        assessment.sent_at = ''
        assessment.delivery_error = result.error or 'Email request failed.'
        service.save()

    response = {
        'id': assessment.id,
        'application_id': application_id,
        'job_id': job_id,
        'stage': stage,
        'status': status,
    }
    if assessment.delivery_error:
        response['error'] = assessment.delivery_error
    return jsonify(response), 201


@assessments_bp.get('/recruiter/jobs/<job_id>/applications/<application_id>/assessments')
def list_application_assessments(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401

    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404

    assessments = get_assessment_service().get_application_assessments(application_id)
    return jsonify([{
        'id': item.id,
        'application_id': item.application_id,
        'job_id': item.job_id,
        'stage': item.stage,
        'status': item.status,
    } for item in assessments])
