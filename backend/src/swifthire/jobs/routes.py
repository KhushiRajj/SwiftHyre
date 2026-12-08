from __future__ import annotations

from datetime import date
from urllib.parse import urlparse

from flask import Blueprint, jsonify, request, session

from .service import get_job_service

jobs_bp = Blueprint('jobs', __name__, url_prefix='/api')


def _validate_company_and_openings(data):
    for field in ('company_website', 'company_linkedin'):
        value = str(data.get(field, '') or '').strip()
        if value:
            parsed = urlparse(value)
            if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
                return f'{field} must be a valid http or https URL'
    if 'openings_count' in data:
        try:
            if int(data['openings_count']) < 1:
                return 'openings_count must be at least 1'
        except (TypeError, ValueError):
            return 'openings_count must be a positive integer'
    if data.get('application_deadline'):
        try:
            date.fromisoformat(str(data['application_deadline']))
        except ValueError:
            return 'application_deadline must be a valid date'
    return None


def _require_recruiter():
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return None
    return recruiter_id


@jobs_bp.post('/recruiter/jobs')
def create_job():
    service = get_job_service()
    recruiter_id = _require_recruiter()
    if recruiter_id is None:
        return jsonify({'error': 'authentication required'}), 401

    data = request.get_json(silent=True) or {}
    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    if not title or not description:
        return jsonify({'error': 'title and description are required'}), 400
    metadata_error = _validate_company_and_openings(data)
    if metadata_error:
        return jsonify({'error': metadata_error}), 400
    coding_url = str(data.get('coding_assessment_url', '')).strip()
    stages = data.get('stage_order') or []
    if not isinstance(stages, list) or any(not isinstance(stage, str) for stage in stages):
        return jsonify({'error': 'stage_order must be a list of stage names'}), 400
    criteria = data.get('screening_criteria', [])
    if not isinstance(criteria, list) or any(not isinstance(item, str) for item in criteria) or len(criteria) > 20:
        return jsonify({'error': 'screening_criteria must contain at most 20 strings'}), 400
    if 'screening_threshold' in data:
        try:
            if not 0 <= int(data['screening_threshold']) <= 100:
                raise ValueError
        except (TypeError, ValueError):
            return jsonify({'error': 'screening_threshold must be between 0 and 100'}), 400
    if coding_url:
        parsed = urlparse(coding_url)
        if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
            return jsonify({'error': 'external coding assessment link must be a valid http or https URL'}), 400

    status = data.get('status', 'draft')
    public_slug = (data.get('public_slug') or None)
    job = service.create_job(
        recruiter_id,
        title,
        description,
        status=status,
        public_slug=public_slug,
        stage_order=data.get('stage_order'),
        recommendation_threshold=data.get('recommendation_threshold'),
        screening_threshold=data.get('screening_threshold'),
        screening_criteria=criteria,
        coding_assessment_url=coding_url,
        company_name=str(data.get('company_name', '')).strip(),
        company_website=str(data.get('company_website', '')).strip(),
        company_linkedin=str(data.get('company_linkedin', '')).strip(),
        openings_count=data.get('openings_count', 1),
        application_deadline=str(data.get('application_deadline', '')).strip(),
    )
    response = jsonify(job.to_dict())
    response.status_code = 201
    return response


@jobs_bp.get('/recruiter/jobs')
def list_jobs():
    service = get_job_service()
    recruiter_id = _require_recruiter()
    if recruiter_id is None:
        return jsonify({'error': 'authentication required'}), 401

    jobs = service.list_for_recruiter(recruiter_id)
    return jsonify([job.to_dict() for job in jobs])


@jobs_bp.get('/recruiter/jobs/<job_id>')
def get_job(job_id: str):
    service = get_job_service()
    recruiter_id = _require_recruiter()
    if recruiter_id is None:
        return jsonify({'error': 'authentication required'}), 401

    job = service.get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403

    return jsonify(job.to_dict())


@jobs_bp.patch('/recruiter/jobs/<job_id>')
def update_job(job_id: str):
    service = get_job_service()
    recruiter_id = _require_recruiter()
    if recruiter_id is None:
        return jsonify({'error': 'authentication required'}), 401

    data = request.get_json(silent=True) or {}
    metadata_error = _validate_company_and_openings(data)
    if metadata_error:
        return jsonify({'error': metadata_error}), 400
    stage_order = data.get('stage_order')
    if stage_order is not None and (not isinstance(stage_order, list) or any(not isinstance(stage, str) for stage in stage_order)):
        return jsonify({'error': 'stage_order must be a list of stage names'}), 400
    if 'screening_criteria' in data and (not isinstance(data['screening_criteria'], list) or len(data['screening_criteria']) > 20 or any(not isinstance(item, str) for item in data['screening_criteria'])):
        return jsonify({'error': 'screening_criteria must contain at most 20 strings'}), 400
    if 'screening_threshold' in data:
        try:
            if not 0 <= int(data['screening_threshold']) <= 100:
                raise ValueError
        except (TypeError, ValueError):
            return jsonify({'error': 'screening_threshold must be between 0 and 100'}), 400
    if 'coding_assessment_url' in data and data['coding_assessment_url']:
        parsed = urlparse(str(data['coding_assessment_url']).strip())
        if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
            return jsonify({'error': 'external coding assessment link must be a valid http or https URL'}), 400
    try:
        job = service.update_job(job_id, recruiter_id, **data)
    except ValueError:
        return jsonify({'error': 'forbidden'}), 403

    return jsonify(job.to_dict())


@jobs_bp.delete('/recruiter/jobs/<job_id>')
def delete_job(job_id: str):
    recruiter_id = _require_recruiter()
    if recruiter_id is None:
        return jsonify({'error': 'authentication required'}), 401
    try:
        get_job_service().delete_job(job_id, recruiter_id)
    except ValueError:
        return jsonify({'error': 'job not found'}), 404
    except RuntimeError as error:
        return jsonify({'error': str(error)}), 409
    return jsonify({'deleted': True})


@jobs_bp.get('/public/jobs/<slug>')
def public_job(slug: str):
    service = get_job_service()
    job = service.get_by_slug(slug)
    if job is None or job.status != 'published':
        return jsonify({'error': 'job not found'}), 404

    return jsonify({
        'id': job.id, 'title': job.title, 'description': job.description,
        'status': job.status, 'public_slug': job.public_slug,
        'company_name': job.company_name, 'company_website': job.company_website,
        'company_linkedin': job.company_linkedin, 'openings_count': job.openings_count,
        'application_deadline': job.application_deadline,
    })


@jobs_bp.get('/public/jobs')
def list_public_jobs():
    today = date.today().isoformat()
    jobs = get_job_service().list_public_jobs(today)
    return jsonify([{
        'id': job.id,
        'title': job.title,
        'description': job.description,
        'status': job.status,
        'public_slug': job.public_slug,
        'company_name': job.company_name,
        'company_website': job.company_website,
        'company_linkedin': job.company_linkedin,
        'openings_count': job.openings_count,
        'application_deadline': job.application_deadline,
    } for job in jobs])
