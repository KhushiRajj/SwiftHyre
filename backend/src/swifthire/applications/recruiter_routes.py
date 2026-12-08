from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, Response, current_app, jsonify, request, session

from ..coding.playlogix import PlaylogixClient, PlaylogixError
from ..jobs.service import get_job_service
from ..notifications.branding import build_coding_assessment_email, send_branded_email, send_email_with_branding
from ..screening.queue import ScreeningQueue
from ..screening import ExtractionError, ResumeExtractor
from .service import get_application_service

recruiter_applications_bp = Blueprint('recruiter_applications', __name__, url_prefix='/api/recruiter')


def _screening_for_job(application, job):
    result = dict(application.screening_result or {})
    if result.get('status') == 'ok' and isinstance(result.get('score'), int) and not isinstance(result.get('score'), bool):
        result['eligible'] = result['score'] >= job.screening_threshold
        result['threshold'] = job.screening_threshold
    return result


def _sync_screening_results(job_id: str | None = None) -> None:
    queue: ScreeningQueue = current_app.extensions['screening_queue']
    service = get_application_service()
    changed = False
    for item in queue.completed_results(job_id):
        application = service.get_by_id(item['application_id'])
        if application is None or application.job_id != item['job_id']:
            continue
        current = application.screening_result or {}
        if current.get('queue_job_id') != item['id']:
            continue
        application.screening_result = {**item['result'], 'queue_job_id': item['id']}
        if item['result'].get('status') == 'ok' and application.status not in {'rejected', 'accepted'} and application.current_stage != 'rejected' and not application.rejected_stage:
            application.status = 'screening_eligible' if item['result'].get('eligible') else 'screening_ineligible'
        changed = True
    if changed:
        service.save()


@recruiter_applications_bp.get('/jobs/<job_id>/applications')
def list_applications(job_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401

    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    _sync_screening_results(job_id)
    applications = get_application_service().list_for_job(job_id)
    return jsonify([{**app.to_dict(), 'screening': _screening_for_job(app, job), 'screening_threshold': job.screening_threshold, 'recommendation_threshold': job.recommendation_threshold, 'shortlist_email_status': app.shortlist_email_status, 'rejected_stage': app.rejected_stage, 'rejection_email_status': app.rejection_email_status, 'rejection_email_sent_at': app.rejection_email_sent_at, 'rejection_email_error': app.rejection_email_error, 'external_coding_result': app.external_coding_result, 'resume_extraction_status': 'ready' if app.resume_extracted_text else 'failed' if app.resume_extraction_error else 'pending', 'resume_extraction_error': app.resume_extraction_error} for app in applications])


@recruiter_applications_bp.post('/jobs/<job_id>/applications/extract')
def extract_applications(job_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    service = get_application_service()
    results = []
    for application in service.list_for_job(job_id):
        if application.current_stage != 'online_assessment' or application.status in {'accepted', 'rejected'}:
            continue
        try:
            cv_bytes = service.read_cv(application)
            if cv_bytes is None:
                raise ExtractionError('CV file is unavailable')
            application.resume_extracted_text = ResumeExtractor().extract(cv_bytes)
            application.resume_extraction_error = None
            results.append({'id': application.id, 'status': 'ready'})
        except (ExtractionError, ValueError, OSError) as error:
            application.resume_extracted_text = None
            application.resume_extraction_error = str(error)
            results.append({'id': application.id, 'status': 'failed', 'error': str(error)})
    service.save()
    return jsonify({'extracted': sum(item['status'] == 'ready' for item in results), 'failed': sum(item['status'] == 'failed' for item in results), 'results': results})


@recruiter_applications_bp.post('/jobs/<job_id>/applications/screen')
def screen_applications(job_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    service = get_application_service()
    applications = service.list_for_job(job_id)
    queue: ScreeningQueue = current_app.extensions['screening_queue']
    queued = []
    for application in applications:
        if application.current_stage != 'online_assessment' or application.status not in {'pending', 'screening_eligible', 'screening_ineligible', 'screening_failed'}:
            continue
        if not application.resume_extracted_text:
            continue
        queue_item = queue.enqueue(job_id, application.id)
        application.screening_result = {
            'status': 'queued' if queue_item['status'] in {'queued', 'processing'} else 'screening_failed',
            'score': None, 'eligible': False, 'criteria': [],
            'summary': 'Waiting for the screening worker.' if queue_item['status'] in {'queued', 'processing'} else 'Screening job failed. You can retry it.',
            'method': 'model', 'queue_job_id': queue_item['id'],
        }
        queued.append(application.id)
    if not queued:
        return jsonify({'error': 'Extract the CV text before running AI screening.'}), 409
    service.save()
    return jsonify({
        'queued': len(queued),
        'screened': 0,
        'total': len(applications),
        'method': 'queued',
        'results': [{'id': item.id, 'screening': item.screening_result} for item in applications if item.id in queued],
    })


@recruiter_applications_bp.get('/jobs/<job_id>/applications/<application_id>')
def get_application(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401

    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    _sync_screening_results(job_id)
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404

    response = application.to_dict()
    response['screening'] = _screening_for_job(application, job) or {
        'score': None, 'criteria': [], 'summary': 'Not screened yet.', 'status': 'pending',
    }
    response['resume_extracted_text'] = application.resume_extracted_text
    response['resume_extraction_error'] = application.resume_extraction_error
    response['resume_extraction_status'] = 'ready' if application.resume_extracted_text else 'failed' if application.resume_extraction_error else 'pending'
    response['external_coding_result'] = application.external_coding_result
    coding_configs = application.coding_assessment_configs or {}
    response['coding_assessment_configs'] = coding_configs
    response['coding_assessment_config'] = coding_configs.get(application.current_stage)
    if not coding_configs:
        response['coding_assessment_config'] = application.coding_assessment_config
    playlogix_assessments = application.playlogix_assessments or {}
    response['playlogix_assessments'] = playlogix_assessments
    response['playlogix_assessment'] = playlogix_assessments.get(application.current_stage)
    if not playlogix_assessments:
        response['playlogix_assessment'] = application.playlogix_assessment
    response['external_coding_results'] = application.external_coding_results or {}
    response['hr_round'] = application.hr_round
    response['shortlist_email_status'] = application.shortlist_email_status
    response['eligibility_email_status'] = application.eligibility_email_status
    response['rejected_stage'] = application.rejected_stage
    response['rejection_email_status'] = application.rejection_email_status
    response['rejection_email_sent_at'] = application.rejection_email_sent_at
    response['rejection_email_error'] = application.rejection_email_error
    response['acceptance_email_status'] = application.acceptance_email_status
    response['acceptance_email_sent_at'] = application.acceptance_email_sent_at
    response['acceptance_email_error'] = application.acceptance_email_error
    response['recommendation_threshold'] = job.recommendation_threshold
    response['screening_threshold'] = job.screening_threshold
    return jsonify(response)


@recruiter_applications_bp.get('/jobs/<job_id>/applications/<application_id>/cv')
def download_application_cv(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401

    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    cv_bytes = get_application_service().read_cv(application)
    if cv_bytes is None:
        return jsonify({'error': 'CV file is unavailable'}), 404

    return Response(
        cv_bytes,
        mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="{application.id}-cv.pdf"'},
    )


@recruiter_applications_bp.post('/jobs/<job_id>/applications/<application_id>/eligibility-email')
def send_eligibility_email(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    if application.status in {'rejected', 'accepted'}:
        return jsonify({'error': 'candidate is no longer active in this hiring process'}), 409
    screening = _screening_for_job(application, job)
    if not screening.get('eligible'):
        return jsonify({'error': 'candidate must pass CV screening before sending the eligibility email'}), 409
    if application.eligibility_email_status == 'sent':
        return jsonify({'error': 'eligibility email has already been sent'}), 409

    company = job.company_name.strip() if job.company_name else 'SwiftHyre'
    subject = f'You qualified in CV screening for {job.title}'
    result = send_branded_email(
        current_app.extensions['email_sender'], application.email, subject,
        f'eligibility:{application.id}', recipient_name=application.applicant_name,
        heading='You are moving forward',
        paragraphs=[
            f'Congratulations. Your application for {job.title} at {company} has met the requirements to progress beyond the CV screening stage.',
            'The hiring team will share details of the next assessment or process update with you by email. Please keep an eye on your inbox.',
        ],
        company_name=company, category='Application progress',
    )
    application.eligibility_email_status = result.status
    if result.status == 'sent':
        application.eligibility_email_sent_at = datetime.now(timezone.utc).isoformat()
    get_application_service().save()
    return jsonify({
        'status': result.status,
        'error': result.error,
        'eligibility_email_status': application.eligibility_email_status,
    })


@recruiter_applications_bp.post('/jobs/<job_id>/applications/<application_id>/rejection-email')
def retry_rejection_email(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    if application.status != 'rejected':
        return jsonify({'error': 'candidate is not rejected'}), 409
    if application.rejection_email_status == 'sent':
        return jsonify({'error': 'rejection email has already been sent'}), 409

    from ..workflow.service import send_rejection_email
    result = send_rejection_email(application, job, retry=True)
    get_application_service().save()
    return jsonify({
        'status': result.status,
        'error': result.error,
        'rejection_email_status': application.rejection_email_status,
        'rejection_email_error': application.rejection_email_error,
    })


@recruiter_applications_bp.post('/jobs/<job_id>/applications/<application_id>/acceptance-email')
def retry_acceptance_email(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    if application.status != 'accepted':
        return jsonify({'error': 'candidate is not accepted'}), 409
    if application.acceptance_email_status == 'sent':
        return jsonify({'error': 'acceptance email has already been sent'}), 409
    from ..workflow.service import send_acceptance_email
    result = send_acceptance_email(application, job, retry=True)
    get_application_service().save()
    return jsonify({'status': result.status, 'error': result.error,
                    'acceptance_email_status': application.acceptance_email_status,
                    'acceptance_email_error': application.acceptance_email_error})


@recruiter_applications_bp.post('/jobs/<job_id>/applications/<application_id>/shortlist')
def shortlist_application(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    if application.status in {'rejected', 'accepted'}:
        return jsonify({'error': 'candidate is no longer active in this hiring process'}), 409
    if application.current_stage != 'coding_assessment':
        return jsonify({'error': 'advance the candidate to coding round 1 before sending its invitation'}), 409
    if not job.coding_assessment_url:
        return jsonify({'error': 'add the external coding assessment link to this job first'}), 409
    result = send_branded_email(
        current_app.extensions['email_sender'], application.email,
        f'Coding assessment invitation for {job.title} | SwiftHyre',
        f'shortlist:{application.id}', recipient_name=application.applicant_name,
        heading='You have been shortlisted',
        paragraphs=[
            f'The hiring team has moved your application for {job.title} at {job.company_name.strip() if job.company_name else "SwiftHyre"} to the coding assessment stage.',
            'Please use the secure link below to complete the coding assessment. Candidates who meet the required score in Coding Assessment 2 will be invited to the HR interview.',
        ],
        company_name=job.company_name.strip() if job.company_name else 'SwiftHyre',
        category='Coding assessment', action_label='Open coding assessment',
        action_url=job.coding_assessment_url,
    )
    application.shortlist_email_status = result.status
    if result.status == 'sent':
        application.status = 'shortlisted'
    get_application_service().save()
    return jsonify({'status': result.status, 'error': result.error})


@recruiter_applications_bp.post('/jobs/<job_id>/applications/<application_id>/coding-result')
def record_external_coding_result(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    if application.current_stage not in {'coding_assessment', 'coding_assessment_2'} or application.status in {'rejected', 'accepted'}:
        return jsonify({'error': 'candidate is not currently awaiting a coding result'}), 409
    stage = application.current_stage
    if stage == 'coding_assessment' and application.shortlist_email_status != 'sent':
        return jsonify({'error': 'candidate must receive the coding round 1 invitation before a score can be recorded'}), 409
    payload = request.get_json(silent=True) or {}
    score = payload.get('score')
    if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
        return jsonify({'error': 'score must be an integer from 0 to 100'}), 400
    result_entry = {
        'score': score,
        'summary': str(payload.get('summary', '')).strip()[:2000],
        'recorded_at': datetime.now(timezone.utc).isoformat(),
    }
    application.external_coding_result = result_entry
    results_by_stage = dict(application.external_coding_results or {})
    results_by_stage[stage] = result_entry
    application.external_coding_results = results_by_stage
    application.status = 'coding_completed' if score >= job.recommendation_threshold else 'coding_not_passed'
    get_application_service().save()
    outcome = None
    if stage == 'coding_assessment_2':
        from ..hr_rounds.service import process_coding_round_2_result
        outcome = process_coding_round_2_result(application, job)
    return jsonify({'status': application.status, 'external_coding_result': application.external_coding_result, 'outcome': outcome})


@recruiter_applications_bp.put('/jobs/<job_id>/applications/<application_id>/coding-assessment-config')
def save_coding_assessment_config(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    if application.current_stage not in {'coding_assessment', 'coding_assessment_2'} or application.status in {'accepted', 'rejected'}:
        return jsonify({'error': 'candidate is not in a coding assessment round'}), 409
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({'error': 'request body must be an object'}), 400
    level = payload.get('level')
    difficulty = payload.get('difficulty')
    if not isinstance(level, str) or level not in {'entry', 'junior', 'mid', 'senior', 'staff'}:
        return jsonify({'error': 'level must be entry, junior, mid, senior, or staff'}), 400
    if not isinstance(difficulty, str) or difficulty not in {'easy', 'medium', 'hard'}:
        return jsonify({'error': 'difficulty must be easy, medium, or hard'}), 400

    def clean_list(name: str, maximum: int) -> list[str] | None:
        values = payload.get(name)
        if not isinstance(values, list) or not 1 <= len(values) <= maximum:
            return None
        cleaned = []
        for value in values:
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 300:
                return None
            normalized = value.strip()
            if normalized not in cleaned:
                cleaned.append(normalized)
        return cleaned

    topics = clean_list('topics', 10)
    resume_points = clean_list('resume_points', 15)
    technologies = clean_list('technologies', 20)
    if topics is None or resume_points is None or technologies is None:
        return jsonify({'error': 'topics, resume_points, and technologies must be non-empty lists of valid text items'}), 400
    config = {
        'level': level, 'difficulty': difficulty, 'topics': topics,
        'resume_points': resume_points, 'technologies': technologies,
        'updated_at': datetime.now(timezone.utc).isoformat(),
    }
    application.coding_assessment_config = config
    configs = dict(application.coding_assessment_configs or {})
    configs[application.current_stage] = config
    application.coding_assessment_configs = configs
    get_application_service().save()
    return jsonify({'stage': application.current_stage, 'config': config})


@recruiter_applications_bp.post('/jobs/<job_id>/applications/<application_id>/playlogix/assessment')
def create_playlogix_assessment(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    if application.current_stage not in {'coding_assessment', 'coding_assessment_2'} or application.status in {'accepted', 'rejected'}:
        return jsonify({'error': 'candidate is not in an active coding assessment round'}), 409

    payload = request.get_json(silent=True)
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        return jsonify({'error': 'request body must be an object'}), 400

    difficulty_level = payload.get('difficulty_level', 'medium')
    if not isinstance(difficulty_level, str) or difficulty_level not in {'easy', 'medium', 'hard'}:
        return jsonify({'error': 'difficulty_level must be easy, medium, or hard'}), 400
    dsa_count = payload.get('dsa_count', 2)
    if isinstance(dsa_count, bool) or not isinstance(dsa_count, int) or not 1 <= dsa_count <= 10:
        return jsonify({'error': 'dsa_count must be an integer between 1 and 10'}), 400
    aptitude = payload.get('aptitude', True)
    if not isinstance(aptitude, bool):
        return jsonify({'error': 'aptitude must be a boolean'}), 400

    stage = application.current_stage
    assessments = dict(application.playlogix_assessments or {})
    existing = assessments.get(stage)
    if existing and existing.get('status') in {'invited', 'completed'}:
        return jsonify({'error': 'Playlogix assessment has already been sent for this stage'}), 409

    if existing and existing.get('status') == 'email_failed':
        assessment = dict(existing)
    else:
        try:
            created = PlaylogixClient.from_config(current_app.config).create_assessment(
                candidate_id=application.id,
                candidate_name=application.applicant_name,
                difficulty_level=difficulty_level,
                dsa_count=dsa_count,
                aptitude=aptitude,
                candidate_email=application.email,
                callback_url=str(current_app.config.get('PLAYLOGIX_CALLBACK_URL') or ''),
            )
        except PlaylogixError as exc:
            return jsonify({'error': str(exc)}), 502

        assessment = {
            'provider': 'playlogix',
            'stage': stage,
            'provider_assessment_id': created['provider_assessment_id'],
            'assessment_link': created['assessment_link'],
            'raw_format': created['raw_format'],
            'difficulty_level': difficulty_level,
            'dsa_count': dsa_count,
            'aptitude': aptitude,
            'created_at': datetime.now(timezone.utc).isoformat(),
            'status': 'pending',
        }

    round_number = 2 if stage == 'coding_assessment_2' else 1
    subject, body, html_body, inline_images = build_coding_assessment_email(
        candidate_name=application.applicant_name,
        job_title=job.title,
        company_name=job.company_name,
        round_number=round_number,
        assessment_link=assessment['assessment_link'],
        difficulty_level=assessment.get('difficulty_level', difficulty_level),
        dsa_count=assessment.get('dsa_count', dsa_count),
        aptitude=assessment.get('aptitude', aptitude),
    )
    result = send_email_with_branding(
        current_app.extensions['email_sender'],
        application.email,
        subject,
        body,
        f'playlogix:{application.id}:{stage}',
        html=html_body,
        inline_images=inline_images,
    )
    application.shortlist_email_status = result.status
    if result.status == 'sent':
        assessment['status'] = 'invited'
        assessment['invited_at'] = datetime.now(timezone.utc).isoformat()
        assessment.pop('email_error', None)
        application.status = 'shortlisted'
    else:
        assessment['status'] = 'email_failed'
        assessment['email_error'] = result.error

    assessments[stage] = assessment
    application.playlogix_assessments = assessments
    application.playlogix_assessment = assessment
    get_application_service().save()
    return jsonify({
        'status': result.status,
        'error': result.error,
        'playlogix_assessment': assessment,
    })


@recruiter_applications_bp.post('/jobs/<job_id>/applications/<application_id>/playlogix/sync')
def sync_playlogix_assessment(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    if application.current_stage not in {'coding_assessment', 'coding_assessment_2'} or application.status in {'accepted', 'rejected'}:
        return jsonify({'error': 'candidate is not in an active coding assessment round'}), 409

    stage = application.current_stage
    assessments = dict(application.playlogix_assessments or {})
    assessment = assessments.get(stage) or (application.playlogix_assessment if not assessments else None)
    if not assessment or not assessment.get('provider_assessment_id'):
        return jsonify({'error': 'no Playlogix assessment exists for the current stage'}), 409

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({'error': 'request body must be an object'}), 400
    mock_score = payload.get('mock_score')
    if mock_score is not None:
        if isinstance(mock_score, bool) or not isinstance(mock_score, int) or not 0 <= mock_score <= 100:
            return jsonify({'error': 'mock_score must be an integer between 0 and 100'}), 400

    try:
        res = PlaylogixClient.from_config(current_app.config).fetch_results(
            assessment['provider_assessment_id'],
            mock_score=mock_score,
        )
    except PlaylogixError as exc:
        return jsonify({'error': str(exc)}), 502

    now_iso = datetime.now(timezone.utc).isoformat()
    res_status = res.get('status')
    if res.get('score') is None:
        updated_assessment = dict(assessment)
        if res_status:
            updated_assessment['provider_status'] = res_status
        details = res.get('details') or {}
        if 'integrity_violation_count' in details:
            updated_assessment['integrity_violation_count'] = details['integrity_violation_count']
        if res_status == 'cancelled':
            updated_assessment['status'] = 'cancelled'
            updated_assessment['synced_at'] = now_iso
            application.status = 'coding_not_passed'
        assessments[stage] = updated_assessment
        application.playlogix_assessments = assessments
        application.playlogix_assessment = updated_assessment
        get_application_service().save()
        return jsonify({
            'status': res_status or 'in_progress',
            'in_progress': res_status in {'pending', 'in_progress'},
            'message': res.get('summary') or 'Playlogix assessment is still in progress.',
            'playlogix_assessment': updated_assessment,
        })

    external_coding_result = {
        'score': res['score'],
        'summary': res['summary'],
        'recorded_at': now_iso,
        'provider': 'playlogix',
        'raw_format': res['raw_format'],
        'details': res['details'],
    }
    application.external_coding_result = external_coding_result
    results_by_stage = dict(application.external_coding_results or {})
    results_by_stage[stage] = external_coding_result
    application.external_coding_results = results_by_stage

    updated_assessment = dict(assessment)
    updated_assessment['status'] = 'completed'
    updated_assessment['synced_at'] = now_iso
    assessments[stage] = updated_assessment
    application.playlogix_assessments = assessments
    application.playlogix_assessment = updated_assessment

    application.status = 'coding_completed' if res['score'] >= job.recommendation_threshold else 'coding_not_passed'
    get_application_service().save()
    outcome = None
    if stage == 'coding_assessment_2':
        from ..hr_rounds.service import process_coding_round_2_result
        outcome = process_coding_round_2_result(application, job)
    return jsonify({
        'status': application.status,
        'external_coding_result': external_coding_result,
        'playlogix_assessment': updated_assessment,
        'outcome': outcome,
    })
