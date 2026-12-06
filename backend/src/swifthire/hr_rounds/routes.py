from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request, session

from ..ai.cloud_provider import CloudModelProvider
from ..applications.service import get_application_service
from ..jobs.service import get_job_service
from ..screening.extractor import ExtractionError, ResumeExtractor

hr_rounds_bp = Blueprint('hr_rounds', __name__, url_prefix='/api/recruiter')


def _context(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return None, (jsonify({'error': 'authentication required'}), 401)
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return None, (jsonify({'error': 'forbidden'}), 403)
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return None, (jsonify({'error': 'application not found'}), 404)
    if 'hr_round' not in job.stage_order or application.current_stage != 'hr_round':
        return None, (jsonify({'error': 'candidate is not in the HR round'}), 409)
    if application.status in {'accepted', 'rejected'}:
        return None, (jsonify({'error': 'candidate is no longer active in this hiring process'}), 409)
    return (job, application), None


def _model():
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


def _valid_result(result) -> dict | None:
    if not isinstance(result, dict):
        return None
    score, summary = result.get('score'), result.get('summary')
    recommendation, criteria = result.get('recommendation'), result.get('criteria')
    if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
        return None
    if not isinstance(summary, str) or not summary.strip() or recommendation not in {'strong_fit', 'mixed_fit', 'weak_fit'}:
        return None
    if not isinstance(criteria, list) or not criteria:
        return None
    clean = []
    for item in criteria:
        if not isinstance(item, dict):
            return None
        item_score = item.get('score')
        if (isinstance(item_score, bool) or not isinstance(item_score, int) or not 0 <= item_score <= 100
                or not isinstance(item.get('name'), str) or not item['name'].strip()
                or not isinstance(item.get('evidence'), str) or not item['evidence'].strip()):
            return None
        clean.append({'name': item['name'].strip()[:120], 'score': item_score, 'evidence': item['evidence'].strip()[:2000]})
    return {'score': score, 'summary': summary.strip()[:4000], 'recommendation': recommendation, 'criteria': clean}


@hr_rounds_bp.get('/jobs/<job_id>/applications/<application_id>/hr-round')
def get_hr_round(job_id: str, application_id: str):
    context, error = _context(job_id, application_id)
    if error:
        return error
    _, application = context
    return jsonify(application.hr_round or {'status': 'not_started'})


@hr_rounds_bp.post('/jobs/<job_id>/applications/<application_id>/hr-round/prepare')
def prepare_hr_round(job_id: str, application_id: str):
    context, error = _context(job_id, application_id)
    if error:
        return error
    job, application = context
    provider = _model()
    if not provider.configured:
        return jsonify({'error': 'HR interview assistance requires a configured model provider.'}), 503
    try:
        raw = provider.complete(job_description=job.description, resume_text=_resume_text(application), task='hr_round_questions')
    except (ExtractionError, RuntimeError, ValueError) as exc:
        return jsonify({'error': str(exc)}), 503
    questions = raw.get('questions') if isinstance(raw, dict) else None
    if not isinstance(questions, list) or not 3 <= len(questions) <= 8:
        return jsonify({'error': 'Model returned an invalid HR interview kit.'}), 503
    clean_questions = []
    for item in questions:
        if not isinstance(item, dict):
            return jsonify({'error': 'Model returned an invalid HR interview kit.'}), 503
        question, competency = item.get('question'), item.get('competency')
        if not isinstance(question, str) or not question.strip() or not isinstance(competency, str) or not competency.strip():
            return jsonify({'error': 'Model returned an invalid HR interview kit.'}), 503
        clean_questions.append({'question': question.strip()[:1000], 'competency': competency.strip()[:120]})
    application.hr_round = {
        'status': 'prepared', 'questions': clean_questions, 'answers': [],
        'prepared_at': datetime.now(timezone.utc).isoformat(), 'result': None,
    }
    get_application_service().save()
    return jsonify(application.hr_round), 201


@hr_rounds_bp.post('/jobs/<job_id>/applications/<application_id>/hr-round/evaluate')
def evaluate_hr_round(job_id: str, application_id: str):
    context, error = _context(job_id, application_id)
    if error:
        return error
    job, application = context
    current = application.hr_round or {}
    questions = current.get('questions')
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({'error': 'request body must be an object'}), 400
    answers = payload.get('answers')
    if not isinstance(questions, list) or not isinstance(answers, list) or len(answers) != len(questions):
        return jsonify({'error': 'Submit an answer or recruiter note for every prepared question.'}), 400
    clean_answers = []
    for index, (question, answer) in enumerate(zip(questions, answers)):
        if not isinstance(answer, dict):
            return jsonify({'error': 'Each answer must include candidate response and optional recruiter notes.'}), 400
        response = answer.get('answer', '').strip() if isinstance(answer.get('answer', ''), str) else ''
        notes = answer.get('recruiter_notes', '').strip() if isinstance(answer.get('recruiter_notes', ''), str) else ''
        if not response and not notes:
            return jsonify({'error': f'Add a response or recruiter notes for question {index + 1}.'}), 400
        clean_answers.append({
            'question': question['question'], 'competency': question['competency'],
            'candidate_answer': response[:12000], 'recruiter_notes': notes[:4000],
        })
    provider = _model()
    if not provider.configured:
        return jsonify({'error': 'HR interview evaluation requires a configured model provider.'}), 503
    try:
        raw = provider.complete(job_description=job.description, resume_text=_resume_text(application), task='hr_round_evaluation', history=clean_answers)
    except (ExtractionError, RuntimeError, ValueError) as exc:
        return jsonify({'error': str(exc)}), 503
    result = _valid_result(raw)
    if result is None:
        return jsonify({'error': 'Model returned an invalid HR interview evaluation.'}), 503
    current.update({
        'status': 'completed', 'answers': clean_answers, 'result': result,
        'evaluated_at': datetime.now(timezone.utc).isoformat(),
        'review_notice': 'Model-generated evidence summary for recruiter review; not a hiring decision.',
    })
    application.hr_round = current
    get_application_service().save()
    return jsonify(current)
