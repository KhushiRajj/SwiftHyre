from __future__ import annotations

from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request, session

from ..ai.cloud_provider import CloudModelProvider
from ..applications.service import get_application_service
from ..jobs.service import get_job_service
from ..notifications.base import EmailSender
from ..screening.extractor import ExtractionError, ResumeExtractor
from .service import Interview, get_interview_service

interviews_bp = Blueprint('interviews', __name__, url_prefix='/api')
MAX_QUESTIONS = 5


def _valid_question(result) -> str | None:
    if not isinstance(result, dict):
        return None
    question = result.get('question')
    if not isinstance(question, str) or not 8 <= len(question.strip()) <= 2000:
        return None
    return question.strip()


def _valid_evaluation(result) -> dict | None:
    if not isinstance(result, dict):
        return None
    score = result.get('score')
    summary = result.get('summary')
    recommendation = result.get('recommendation')
    criteria = result.get('criteria')
    if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
        return None
    if not isinstance(summary, str) or not summary.strip() or recommendation not in {'strong_fit', 'mixed_fit', 'weak_fit'}:
        return None
    if not isinstance(criteria, list) or not criteria:
        return None
    normalized = []
    for item in criteria:
        if not isinstance(item, dict):
            return None
        criterion_score = item.get('score')
        name, evidence = item.get('name'), item.get('evidence')
        if isinstance(criterion_score, bool) or not isinstance(criterion_score, int) or not 0 <= criterion_score <= 100:
            return None
        if not isinstance(name, str) or not name.strip() or not isinstance(evidence, str) or not evidence.strip():
            return None
        normalized.append({'name': name.strip(), 'score': criterion_score, 'evidence': evidence.strip()[:2000]})
    return {'score': score, 'summary': summary.strip()[:4000], 'recommendation': recommendation, 'criteria': normalized}


def _context(interview: Interview):
    application = get_application_service().get_by_id(interview.application_id)
    job = get_job_service().get_by_id(interview.job_id)
    if application is None or job is None:
        return None
    cv = get_application_service().read_cv(application)
    if cv is None:
        raise ExtractionError('candidate CV is unavailable')
    return ResumeExtractor().extract(cv), job.description


@interviews_bp.post('/recruiter/jobs/<job_id>/applications/<application_id>/interview-invite')
def invite_ai_interview(job_id: str, application_id: str):
    recruiter_id = session.get('recruiter_id')
    if not recruiter_id:
        return jsonify({'error': 'authentication required'}), 401
    job = get_job_service().get_by_id(job_id)
    if job is None or job.recruiter_id != recruiter_id:
        return jsonify({'error': 'forbidden'}), 403
    application = get_application_service().get_by_id(application_id)
    if application is None or application.job_id != job_id:
        return jsonify({'error': 'application not found'}), 404
    if application.current_stage != 'ai_interview' or application.status in {'rejected', 'accepted'}:
        return jsonify({'error': 'candidate is not at the AI interview stage'}), 409
    coding_stages = [stage for stage in job.stage_order if stage in {'coding_assessment', 'coding_assessment_2'}]
    if coding_stages:
        last_coding_stage = coding_stages[-1]
        coding = (application.external_coding_results or {}).get(last_coding_stage) or (
            application.external_coding_result if last_coding_stage == 'coding_assessment' else None
        )
        coding_passed = bool(coding) and isinstance(coding.get('score'), int) and not isinstance(coding.get('score'), bool) and coding['score'] >= job.recommendation_threshold
        if not coding_passed:
            from ..workflow.service import get_workflow_service
            has_rec_advance = any(
                d.decision == 'advance' and d.expected_stage == last_coding_stage and d.status == 'recommendation'
                for d in get_workflow_service().list_decisions_for_application(application_id)
            )
            if not has_rec_advance:
                return jsonify({'error': 'candidate must meet the coding assessment threshold before interview'}), 409
    if any(item.status in {'pending', 'completed'} for item in get_interview_service().list_for_application(application_id)):
        return jsonify({'error': 'an active or completed AI interview already exists'}), 409

    provider = CloudModelProvider(
        endpoint=current_app.config.get('SWIFTHYRE_MODEL_ENDPOINT'),
        api_key=current_app.config.get('SWIFTHYRE_MODEL_API_KEY'),
        model=current_app.config.get('SWIFTHYRE_MODEL_NAME'),
    )
    if not provider.configured:
        return jsonify({'error': 'AI interview requires a configured model provider'}), 503
    try:
        resume_text, description = _context(Interview('', '', application_id, job_id, ''))
        generated = provider.complete(job_description=description, resume_text=resume_text, task='interview_question', history=[])
        question = _valid_question(generated)
        if question is None:
            raise RuntimeError('model returned no interview question')
    except (ExtractionError, RuntimeError, ValueError) as error:
        return jsonify({'error': str(error)}), 503

    interview = get_interview_service().create(application_id, job_id, question)
    url = f"{current_app.config['FRONTEND_BASE_URL'].rstrip('/')}/interviews/{quote(interview.token, safe='')}"
    result = current_app.extensions['email_sender'].send(
        application.email, f'AI interview invitation for {job.title}',
        f"Hi {application.applicant_name},\n\nYou are invited to a structured AI interview for {job.title}. The interview asks up to {MAX_QUESTIONS} questions about your CV, projects, and the job requirements.\n\nStart here:\n{url}",
        f'ai-interview:{interview.id}',
    )
    if result.status != 'sent':
        interview.status = 'invite_failed'
        interview.error = result.error
        get_interview_service().save()
    else:
        application.status = 'ai_interview_invited'
        get_application_service().save()
    return jsonify({'status': result.status, 'error': result.error}), (200 if result.status == 'sent' else 502)


@interviews_bp.get('/interviews/<token>')
def get_interview(token: str):
    interview = get_interview_service().get_by_token(token)
    if interview is None or interview.status not in {'pending', 'completed'}:
        return jsonify({'error': 'interview link is invalid or unavailable'}), 404
    if interview.status == 'completed':
        return jsonify({'status': 'completed'})
    return jsonify({'status': 'pending', 'question_number': len(interview.transcript) + 1, 'total_questions': MAX_QUESTIONS, 'question': interview.question})


@interviews_bp.post('/interviews/<token>/answer')
def answer_interview(token: str):
    interview = get_interview_service().get_by_token(token)
    if interview is None or interview.status != 'pending':
        return jsonify({'error': 'interview link is invalid or complete'}), 404
    payload = request.get_json(silent=True) or {}
    answer = payload.get('answer')
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 12000:
        return jsonify({'error': 'answer must contain between 1 and 12000 characters'}), 400
    provider = CloudModelProvider(
        endpoint=current_app.config.get('SWIFTHYRE_MODEL_ENDPOINT'),
        api_key=current_app.config.get('SWIFTHYRE_MODEL_API_KEY'),
        model=current_app.config.get('SWIFTHYRE_MODEL_NAME'),
    )
    try:
        resume_text, description = _context(interview)
        interview.transcript.append({'question': interview.question, 'answer': answer.strip()})
        if len(interview.transcript) < MAX_QUESTIONS:
            generated = provider.complete(job_description=description, resume_text=resume_text, task='interview_question', history=interview.transcript)
            question = _valid_question(generated)
            if question is None:
                raise RuntimeError('model returned no follow-up question')
            interview.question = question.strip()
            get_interview_service().save()
            return jsonify({'status': 'pending', 'question_number': len(interview.transcript) + 1, 'total_questions': MAX_QUESTIONS, 'question': interview.question})
        raw_result = provider.complete(job_description=description, resume_text=resume_text, task='interview_evaluation', history=interview.transcript)
        result = _valid_evaluation(raw_result)
        if result is None:
            raise RuntimeError('model returned an invalid interview score')
        interview.result = result
        interview.status = 'completed'
        application = get_application_service().get_by_id(interview.application_id)
        if application:
            application.status = 'ai_interview_completed'
            get_application_service().save()
        get_interview_service().save()
        return jsonify({'status': 'completed', 'result': interview.result})
    except (ExtractionError, RuntimeError, ValueError) as error:
        if interview.transcript and len(interview.transcript) > 0 and interview.transcript[-1].get('answer') == answer.strip():
            interview.transcript.pop()
        get_interview_service().save()
        return jsonify({'error': str(error)}), 503
