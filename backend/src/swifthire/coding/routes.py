from __future__ import annotations

import hmac
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request, session

from ..applications.service import get_application_service
from ..assessments.service import get_assessment_service
from ..jobs.service import get_job_service
from .playlogix import PlaylogixClient, PlaylogixError
from .service import MAX_SOURCE_BYTES, SubmissionInProgress, get_coding_service

_ACTIVE_CODING_STAGES = {'coding_assessment', 'coding_assessment_2'}

coding_bp = Blueprint('coding', __name__, url_prefix='/api')


def _require_recruiter_id() -> str | None:
    recruiter_id = session.get('recruiter_id')
    return recruiter_id if recruiter_id else None


@coding_bp.post('/recruiter/jobs/<job_id>/coding-challenges')
def create_challenge(job_id: str):
    recruiter_id = _require_recruiter_id()
    if recruiter_id is None:
        return jsonify({'error': 'authentication required'}), 401

    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    payload = request.get_json(silent=True) or {}
    title = str(payload.get('title', '')).strip()
    prompt = str(payload.get('prompt', '')).strip()
    allowed_languages = payload.get('allowed_languages') or []
    public_test_cases = payload.get('public_test_cases') or []
    private_test_cases = payload.get('private_test_cases') or []

    if (
        not title
        or not prompt
        or not isinstance(allowed_languages, list)
        or not allowed_languages
        or any(not isinstance(language, str) or not language.strip() for language in allowed_languages)
        or not isinstance(public_test_cases, list)
        or not isinstance(private_test_cases, list)
        or not private_test_cases
    ):
        return jsonify({'error': 'title, prompt, allowed languages and at least one private test case are required'}), 400

    try:
        challenge = get_coding_service().create_challenge(
            job_id=job_id,
            recruiter_id=recruiter_id,
            title=title,
            prompt=prompt,
            allowed_languages=allowed_languages,
            public_test_cases=public_test_cases,
            private_test_cases=private_test_cases,
        )
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    response = jsonify(challenge.to_dict(include_private=True))
    response.status_code = 201
    return response


@coding_bp.get('/public/jobs/<slug>/coding-challenges')
def list_public_challenges(slug: str):
    job = get_job_service().get_by_slug(slug)
    if job is None or job.status != 'published':
        return jsonify({'error': 'job not found'}), 404

    challenges = get_coding_service().list_for_job(job.id)
    return jsonify([challenge.to_public_dict() for challenge in challenges])


@coding_bp.post('/public/coding-challenges/<challenge_id>/submissions')
def submit_challenge(challenge_id: str):
    service = get_coding_service()
    challenge = service.get_by_id(challenge_id)
    if challenge is None:
        return jsonify({'error': 'challenge not found'}), 404

    payload = request.get_json(silent=True) or {}
    language = str(payload.get('language', '')).strip().lower()
    source = payload.get('source', '')

    if not isinstance(source, str):
        return jsonify({'error': 'source is required'}), 400
    if '\x00' in source:
        return jsonify({'error': 'source cannot contain NUL characters'}), 400
    try:
        source_bytes = source.encode('utf-8')
    except UnicodeEncodeError:
        return jsonify({'error': 'source must be valid UTF-8'}), 400
    if len(source_bytes) > MAX_SOURCE_BYTES:
        return jsonify({'error': 'source is too large'}), 400
    if language not in challenge.allowed_languages:
        return jsonify({'error': 'language is not allowed for this challenge'}), 400

    assessment_token = payload.get('assessment_token')
    if not isinstance(assessment_token, str) or not assessment_token:
        return jsonify({'error': 'active coding assessment token required'}), 401

    assessment = get_assessment_service().get_by_token(assessment_token)
    if assessment is None:
        return jsonify({'error': 'assessment not found'}), 404

    application = get_application_service().get_by_id(assessment.application_id)
    if (
        assessment.stage != 'coding_assessment'
        or assessment.job_id != challenge.job_id
        or application is None
        or application.job_id != challenge.job_id
        or application.status == 'rejected'
        or application.current_stage != assessment.stage
    ):
        return jsonify({'error': 'assessment is not valid for the current application stage'}), 403

    existing = service.get_submission_for_application(challenge_id, application.id)
    if assessment.used_token:
        if (
            existing is not None
            and existing.language == language
            and existing.source == source
            and existing.status in {'completed', 'partial'}
        ):
            return jsonify(existing.to_dict()), 200
        return jsonify({'error': 'assessment token has already been used'}), 409
    if assessment.status != 'pending_review':
        return jsonify({'error': 'coding assessment is not available'}), 403

    try:
        submission = service.create_submission(challenge_id, application.id, language, source)
    except SubmissionInProgress as exc:
        return jsonify({'error': str(exc)}), 409
    except (LookupError, ValueError) as exc:
        message = str(exc)
        status = 404 if isinstance(exc, LookupError) else 400
        return jsonify({'error': message}), status

    if submission.status in {'completed', 'partial'}:
        assessment.used_token = True
        assessment.status = 'submitted'
        assessment.score = submission.score_percentage
        get_assessment_service().save()

    response = jsonify(submission.to_dict())
    response.status_code = 201 if existing is None else 200
    return response


@coding_bp.get('/recruiter/jobs/<job_id>/coding-challenges/<challenge_id>/submissions')
def list_challenge_submissions(job_id: str, challenge_id: str):
    recruiter_id = _require_recruiter_id()
    if recruiter_id is None:
        return jsonify({'error': 'authentication required'}), 401

    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    service = get_coding_service()
    challenge = service.get_by_id(challenge_id)
    if challenge is None or challenge.job_id != job_id:
        return jsonify({'error': 'challenge not found'}), 404

    applications = {
        application.id: application
        for application in get_application_service().list_for_job(job_id)
    }
    results = []
    for submission in service.list_submissions(challenge_id):
        application = applications.get(submission.application_id)
        if application is not None:
            results.append(submission.to_recruiter_dict(application.applicant_name))
    return jsonify(results)


def _verify_playlogix_webhook_secret() -> bool:
    mode = str(current_app.config.get('PLAYLOGIX_MODE') or 'mock').strip().lower()
    secret = str(current_app.config.get('PLAYLOGIX_WEBHOOK_SECRET') or '')
    if mode == 'live' and not secret.strip():
        return False
    if not secret.strip():
        return True

    x_secret = request.headers.get('X-Playlogix-Secret')
    auth_header = request.headers.get('Authorization', '')
    bearer_secret = auth_header[7:].strip() if auth_header.lower().startswith('bearer ') else None
    secret_bytes = secret.encode('utf-8')
    matched_x = x_secret is not None and hmac.compare_digest(x_secret.encode('utf-8'), secret_bytes)
    matched_bearer = bearer_secret is not None and hmac.compare_digest(bearer_secret.encode('utf-8'), secret_bytes)
    return matched_x or matched_bearer


def _locate_playlogix_application(
    app_service,
    provider_assessment_id: str | None,
    candidate_id: str | None,
):
    if provider_assessment_id:
        for application in app_service._applications_by_id.values():
            assessments = application.playlogix_assessments
            if isinstance(assessments, dict):
                for stage_key, assessment in assessments.items():
                    if (
                        isinstance(assessment, dict)
                        and assessment.get('provider_assessment_id') == provider_assessment_id
                    ):
                        matched_stage = assessment.get('stage') or stage_key
                        return application, matched_stage
            single = application.playlogix_assessment
            if isinstance(single, dict) and single.get('provider_assessment_id') == provider_assessment_id:
                matched_stage = single.get('stage') or application.current_stage
                return application, matched_stage

    if candidate_id:
        application = app_service.get_by_id(candidate_id)
        if application is not None:
            return application, application.current_stage

    return None, None


@coding_bp.post('/public/coding/playlogix/webhook')
def playlogix_webhook():
    if not _verify_playlogix_webhook_secret():
        return jsonify({'error': 'unauthorized'}), 401

    try:
        parsed = PlaylogixClient.from_config(current_app.config).parse_result_payload(
            request.get_data(),
            request.content_type or '',
        )
    except PlaylogixError as exc:
        return jsonify({'error': str(exc)}), 400

    app_service = get_application_service()
    application, matched_stage = _locate_playlogix_application(
        app_service,
        parsed.get('provider_assessment_id'),
        parsed.get('candidate_id'),
    )
    if application is None:
        return jsonify({'error': 'application not found'}), 404

    if (
        matched_stage != application.current_stage
        or application.current_stage not in _ACTIVE_CODING_STAGES
        or application.status in {'accepted', 'rejected'}
    ):
        return jsonify({'error': 'stale or inactive coding assessment stage'}), 409

    provider_id = parsed.get('provider_assessment_id')
    existing_assessments = dict(application.playlogix_assessments or {})
    existing_stage_assessment = existing_assessments.get(matched_stage)
    existing_results = application.external_coding_results or {}
    if (
        provider_id
        and isinstance(existing_stage_assessment, dict)
        and existing_stage_assessment.get('provider_assessment_id') == provider_id
        and existing_stage_assessment.get('status') == 'completed'
        and matched_stage in existing_results
    ):
        return jsonify({
            'status': application.status,
            'external_coding_result': existing_results[matched_stage],
            'duplicate': True,
        }), 200

    now_iso = datetime.now(timezone.utc).isoformat()
    if parsed.get('score') is None:
        if parsed.get('status') == 'cancelled':
            if isinstance(existing_stage_assessment, dict):
                updated_stage = dict(existing_stage_assessment)
                updated_stage['status'] = 'cancelled'
                updated_stage['provider_status'] = 'cancelled'
                updated_stage['synced_at'] = now_iso
                existing_assessments[matched_stage] = updated_stage
                application.playlogix_assessments = existing_assessments
                application.playlogix_assessment = updated_stage
            application.status = 'coding_not_passed'
            app_service.save()
            return jsonify({'status': 'cancelled'}), 200
        return jsonify({'error': 'Playlogix result payload missing score.'}), 400
    external_coding_result = {
        'score': parsed['score'],
        'summary': parsed['summary'],
        'recorded_at': now_iso,
        'provider': 'playlogix',
        'raw_format': parsed['raw_format'],
        'details': parsed['details'],
    }
    application.external_coding_result = external_coding_result
    results_by_stage = dict(application.external_coding_results or {})
    results_by_stage[matched_stage] = external_coding_result
    application.external_coding_results = results_by_stage

    assessments = dict(application.playlogix_assessments or {})
    stage_assessment = assessments.get(matched_stage)
    if isinstance(stage_assessment, dict):
        updated_stage = dict(stage_assessment)
        updated_stage['status'] = 'completed'
        updated_stage['synced_at'] = now_iso
        assessments[matched_stage] = updated_stage
        application.playlogix_assessments = assessments
        application.playlogix_assessment = updated_stage
    elif isinstance(application.playlogix_assessment, dict):
        updated_assessment = dict(application.playlogix_assessment)
        updated_assessment['status'] = 'completed'
        updated_assessment['synced_at'] = now_iso
        application.playlogix_assessment = updated_assessment

    job = get_job_service().get_by_id(application.job_id)
    threshold = job.recommendation_threshold if job is not None else 75
    application.status = 'coding_completed' if parsed['score'] >= threshold else 'coding_not_passed'
    app_service.save()
    outcome = None
    if matched_stage == 'coding_assessment_2' and job is not None:
        from ..hr_rounds.service import process_coding_round_2_result
        outcome = process_coding_round_2_result(application, job)

    return jsonify({
        'status': application.status,
        'external_coding_result': external_coding_result,
        'outcome': outcome,
    }), 200
