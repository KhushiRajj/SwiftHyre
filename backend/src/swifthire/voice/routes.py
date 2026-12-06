from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import Blueprint, current_app, jsonify, request

from ..ai.cloud_provider import CloudModelProvider
from ..applications.service import get_application_service
from ..interviews.routes import MAX_QUESTIONS, _valid_evaluation
from ..interviews.service import get_interview_service
from ..jobs.service import get_job_service
from ..screening.extractor import ExtractionError, ResumeExtractor

voice_bp = Blueprint('voice_interviews', __name__, url_prefix='/api/voice-interviews')


def _load_context(interview):
    application = get_application_service().get_by_id(interview.application_id)
    job = get_job_service().get_by_id(interview.job_id)
    if application is None or job is None:
        raise LookupError('interview is unavailable')
    cv = get_application_service().read_cv(application)
    if cv is None:
        raise ExtractionError('candidate CV is unavailable')
    return application, job, ResumeExtractor().extract(cv)


@voice_bp.post('/<token>/session')
def create_voice_session(token: str):
    interview = get_interview_service().get_by_token(token)
    if interview is None or interview.status != 'pending':
        return jsonify({'error': 'interview link is invalid or complete'}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get('consent') is not True:
        return jsonify({'error': 'explicit consent is required to process interview audio'}), 400
    api_key = (current_app.config.get('GEMINI_API_KEY') or '').strip()
    if not api_key:
        return jsonify({'error': 'Live voice is unavailable until GEMINI_API_KEY is configured.'}), 503
    try:
        application, job, resume_text = _load_context(interview)
    except (LookupError, ExtractionError) as exc:
        return jsonify({'error': str(exc)}), 409
    system_prompt = (
        'Conduct a structured, job-related candidate interview using speech. Ask one concise question at a time, '
        'starting with this question: ' + interview.question + '. Use follow-ups based only on the candidate answers. '
        f'Ask no more than {MAX_QUESTIONS} questions. Do not ask about or infer protected traits. '
        'Do not score the candidate, make a hiring recommendation, or decide an outcome. This is a conversational interview; '
        'the transcript will be reviewed by a human recruiter.\n\nJOB DESCRIPTION:\n' + job.description[:12000] +
        '\n\nRESUME TEXT:\n' + resume_text[:12000]
    )
    now = datetime.now(timezone.utc)
    body = {
        'uses': 1,
        'expireTime': (now + timedelta(minutes=30)).isoformat().replace('+00:00', 'Z'),
        'newSessionExpireTime': (now + timedelta(minutes=1)).isoformat().replace('+00:00', 'Z'),
        'liveConnectConstraints': {
            'model': current_app.config.get('GEMINI_LIVE_MODEL', 'models/gemini-3.8-live'),
            'config': {
                'responseModalities': ['AUDIO'],
                'inputAudioTranscription': {},
                'outputAudioTranscription': {},
                'sessionResumption': {},
                'systemInstruction': {'parts': [{'text': system_prompt}]},
            },
        },
    }
    req = Request(
        'https://generativelanguage.googleapis.com/v1beta/auth_tokens',
        data=json.dumps(body).encode('utf-8'),
        headers={'x-goog-api-key': api_key, 'Content-Type': 'application/json', 'User-Agent': 'SwiftHyre/1.0'},
        method='POST',
    )
    try:
        with urlopen(req, timeout=15) as response:
            token_result = json.loads(response.read().decode('utf-8'))
    except HTTPError as exc:
        return jsonify({'error': f'Voice provider rejected session setup (HTTP {exc.code}).'}), 502
    except (URLError, TimeoutError, OSError, json.JSONDecodeError):
        return jsonify({'error': 'Could not connect to the voice provider.'}), 502
    ephemeral = token_result.get('name') if isinstance(token_result, dict) else None
    if not isinstance(ephemeral, str) or not ephemeral:
        return jsonify({'error': 'Voice provider returned an invalid session credential.'}), 502
    interview.voice_consent_at = now.isoformat()
    get_interview_service().save()
    return jsonify({'token': ephemeral, 'model': current_app.config.get('GEMINI_LIVE_MODEL', 'models/gemini-3.8-live'), 'api_version': 'v1beta'})


@voice_bp.post('/<token>/complete')
def complete_voice_interview(token: str):
    interview = get_interview_service().get_by_token(token)
    if interview is None or interview.status != 'pending':
        return jsonify({'error': 'interview link is invalid or complete'}), 404
    if not interview.voice_consent_at:
        return jsonify({'error': 'voice interview consent is required'}), 403
    payload = request.get_json(silent=True)
    transcript = payload.get('transcript') if isinstance(payload, dict) else None
    if not isinstance(transcript, list) or not 1 <= len(transcript) <= MAX_QUESTIONS:
        return jsonify({'error': 'voice transcript must contain between one and five question/answer turns'}), 400
    clean = []
    for turn in transcript:
        if not isinstance(turn, dict):
            return jsonify({'error': 'transcript turns are invalid'}), 400
        question, answer = turn.get('question'), turn.get('answer')
        if not isinstance(question, str) or not question.strip() or not isinstance(answer, str) or not answer.strip() or len(answer) > 12000:
            return jsonify({'error': 'each transcript turn must include a question and answer'}), 400
        clean.append({'question': question.strip()[:2000], 'answer': answer.strip()})
    try:
        application, job, resume_text = _load_context(interview)
    except (LookupError, ExtractionError) as exc:
        return jsonify({'error': str(exc)}), 409
    provider = CloudModelProvider(
        endpoint=current_app.config.get('SWIFTHYRE_MODEL_ENDPOINT'),
        api_key=current_app.config.get('SWIFTHYRE_MODEL_API_KEY'),
        model=current_app.config.get('SWIFTHYRE_MODEL_NAME'),
    )
    if not provider.configured:
        return jsonify({'error': 'Interview evaluation requires the configured model provider.'}), 503
    try:
        raw = provider.complete(job_description=job.description, resume_text=resume_text, task='interview_evaluation', history=clean)
    except (RuntimeError, ValueError) as exc:
        return jsonify({'error': str(exc)}), 503
    result = _valid_evaluation(raw)
    if result is None:
        return jsonify({'error': 'Model returned an invalid interview evaluation.'}), 503
    interview.transcript = clean
    interview.result = result
    interview.status = 'completed'
    application.status = 'ai_interview_completed'
    get_application_service().save()
    get_interview_service().save()
    return jsonify({'status': 'completed'})
