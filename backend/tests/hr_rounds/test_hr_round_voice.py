import json
import re
from io import BytesIO
from urllib.parse import quote

from swifthire import create_app
from swifthire.applications.service import get_application_service
from _auth_helpers import register_verified_user


class FakeUrlResponse:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode('utf-8')

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _setup_hr_candidate(
    monkeypatch,
    *,
    resume_text: str | None = 'Built Realtime Ledger in Go and React; 4 years backend experience.',
    cv_bytes: bytes | None = None,
):
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'hr-voice-secret',
        'DATABASE_URL': '',
        'EMAIL_TEST_MODE': True,
        'FRONTEND_BASE_URL': 'http://localhost:5173',
        'GEMINI_API_KEY': 'secret-gemini-key-123',
        'GEMINI_LIVE_MODEL': 'models/gemini-3.8-live',
        'SWIFTHYRE_MODEL_ENDPOINT': 'https://example.test/chat/completions',
        'SWIFTHYRE_MODEL_API_KEY': 'groq-key',
        'SWIFTHYRE_MODEL_NAME': 'test-model',
    })

    recruiter = app.test_client()
    register_verified_user(recruiter, 'Hiring Manager', 'recruiter-hr@example.com')
    job = recruiter.post('/api/recruiter/jobs', json={
        'title': 'Full Stack Team Lead',
        'company_name': 'Acme Cloud',
        'description': 'Lead full-stack web architecture, mentor engineers, and ship reliable APIs.',
        'status': 'published',
        'stage_order': ['online_assessment', 'hr_round'],
        'recommendation_threshold': 70,
    }).get_json()

    applicant = app.test_client()
    register_verified_user(applicant, 'Ada Lovelace', 'ada-hr@example.com', role='applicant')
    pdf_data = (
        cv_bytes
        if cv_bytes is not None
        else b'%PDF-1.4\nBT\n(Built Realtime Ledger project in Go and React) Tj\nET\n%%EOF'
    )
    application = applicant.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={'cv': (BytesIO(pdf_data), 'resume.pdf', 'application/pdf')},
        content_type='multipart/form-data',
    ).get_json()

    with app.app_context():
        svc = get_application_service()
        app_obj = svc.get_by_id(application['id'])
        app_obj.current_stage = 'hr_round'
        app_obj.resume_extracted_text = resume_text
        svc.save()

    monkeypatch.setattr(
        'swifthire.ai.cloud_provider.CloudModelProvider.complete',
        lambda self, **kwargs: {
            'questions': [
                {'question': 'Walk me through your Realtime Ledger project.', 'competency': 'Project experience'},
                {'question': 'How do you handle mentoring and trade-offs as a lead?', 'competency': 'Leadership'},
                {'question': 'What kind of team culture brings out your best work?', 'competency': 'HR fit'},
            ]
        },
    )
    invited = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/hr-round/auto-invite")
    assert invited.status_code == 200
    msg_text = app.extensions['email_sender'].get_messages()[-1]['text']
    match = re.search(r'/hr-interviews/([^\s]+)', msg_text)
    assert match is not None
    token = match.group(1)
    return app, recruiter, applicant, job, application, token


def test_candidate_hr_metadata_includes_candidate_and_company(monkeypatch):
    _, _, applicant, _, _, token = _setup_hr_candidate(monkeypatch)
    res = applicant.get(f'/api/hr-interviews/{quote(token, safe="")}')
    assert res.status_code == 200
    data = res.get_json()
    assert data['status'] == 'invited'
    assert data['job_title'] == 'Full Stack Team Lead'
    assert data['company_name'] == 'Acme Cloud'
    assert data['candidate_name'] == 'Ada Lovelace'


def test_create_session_requires_consent_and_injects_cv_and_projects(monkeypatch):
    _, _, applicant, _, _, token = _setup_hr_candidate(monkeypatch)

    no_consent = applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': False})
    assert no_consent.status_code == 400

    captured = {}

    def fake_urlopen(req, timeout=15):
        captured['body'] = json.loads(req.data.decode('utf-8'))
        captured['headers'] = dict(req.header_items())
        return FakeUrlResponse({'name': 'auth_tokens/ephemeral-abc'})

    monkeypatch.setattr('swifthire.hr_rounds.routes.urlopen', fake_urlopen)

    res = applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True})
    assert res.status_code == 200
    body = res.get_json()
    assert body['token'] == 'auth_tokens/ephemeral-abc'
    assert 'secret-gemini-key-123' not in json.dumps(body)

    instruction = captured['body']['bidiGenerateContentSetup']['systemInstruction']['parts'][0]['text']
    assert 'Ada Lovelace' in instruction
    assert 'Full Stack Team Lead' in instruction
    assert 'Realtime Ledger' in instruction
    assert '4 years backend experience' in instruction
    assert 'casual hr' in instruction.lower()
    assert 'never ask a follow-up' not in instruction.lower()
    realtime_cfg = captured['body']['bidiGenerateContentSetup']['realtimeInputConfig']
    assert realtime_cfg['activityHandling'] == 'START_OF_ACTIVITY_INTERRUPTS'
    assert realtime_cfg['automaticActivityDetection']['silenceDurationMs'] == 5000


def test_create_session_gracefully_handles_storage_error_on_cv_read(monkeypatch):
    from swifthire.storage.base import StorageError

    app, _, applicant, _, application, token = _setup_hr_candidate(monkeypatch, resume_text=None)
    with app.app_context():
        svc = get_application_service()
        monkeypatch.setattr(svc, 'read_cv', lambda _app: (_ for _ in ()).throw(StorageError('missing object')))

    captured = {}
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: captured.update({'body': json.loads(req.data.decode('utf-8'))}) or FakeUrlResponse({'name': 'auth_tokens/ephemeral-storage'}),
    )

    res = applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True})
    assert res.status_code == 200
    instruction = captured['body']['bidiGenerateContentSetup']['systemInstruction']['parts'][0]['text']
    assert 'CV text unavailable' in instruction


def test_create_session_gracefully_handles_unreadable_cv(monkeypatch):
    app, _, applicant, _, application, token = _setup_hr_candidate(
        monkeypatch,
        resume_text='Initial text for invite',
        cv_bytes=b'not-a-valid-pdf',
    )
    with app.app_context():
        svc = get_application_service()
        svc.get_by_id(application['id']).resume_extracted_text = None
        svc.save()

    captured = {}
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: captured.update({'body': json.loads(req.data.decode('utf-8'))}) or FakeUrlResponse({'name': 'auth_tokens/ephemeral-fallback'}),
    )

    res = applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True})
    assert res.status_code == 200
    instruction = captured['body']['bidiGenerateContentSetup']['systemInstruction']['parts'][0]['text']
    assert 'CV text unavailable' in instruction


def test_complete_accepts_natural_conversation_and_persists_turns_and_answers(monkeypatch):
    app, _, applicant, _, application, token = _setup_hr_candidate(monkeypatch)
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: FakeUrlResponse({'name': 'auth_tokens/ephemeral-conv'}),
    )
    assert applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True}).status_code == 200

    eval_calls = []

    def fake_complete(self, *, job_description, resume_text, **kwargs):
        if kwargs.get('task') == 'hr_round_evaluation':
            eval_calls.append(kwargs.get('history'))
            return {
                'score': 89,
                'summary': 'Strong technical ownership and clear communication.',
                'recommendation': 'strong_fit',
                'criteria': [{'name': 'Project Ownership', 'score': 90, 'evidence': 'Led Realtime Ledger rollout.'}],
            }
        raise AssertionError(f"Unexpected task: {kwargs.get('task')}")

    monkeypatch.setattr('swifthire.ai.cloud_provider.CloudModelProvider.complete', fake_complete)

    conversation = [
        {'speaker': 'hr', 'text': 'Hi Ada, tell me about your Realtime Ledger project.'},
        {'speaker': 'candidate', 'text': 'I designed the event-sourcing pipeline in Go and React.'},
        {'speaker': 'hr', 'text': 'What makes a team environment great for you?'},
        {'speaker': 'candidate', 'text': 'Clear ownership, candid code reviews, and steady shipping.'},
    ]
    res = applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/complete', json={'conversation': conversation})
    assert res.status_code == 200
    assert res.get_json() == {'status': 'completed'}
    assert len(eval_calls) == 1
    assert len(eval_calls[0]) == 2

    with app.app_context():
        stored = get_application_service().get_by_id(application['id'])
        assert stored.status == 'hr_round_completed'
        assert stored.hr_round['status'] == 'completed'
        assert len(stored.hr_round['conversation']) == 4
        assert stored.hr_round['answers'][0]['candidate_answer'] == 'I designed the event-sourcing pipeline in Go and React.'
        assert stored.hr_round['result']['score'] == 89


def test_complete_rejects_conversation_without_candidate_turn(monkeypatch):
    _, _, applicant, _, _, token = _setup_hr_candidate(monkeypatch)
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: FakeUrlResponse({'name': 'auth_tokens/ephemeral-empty'}),
    )
    assert applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True}).status_code == 200

    res = applicant.post(
        f'/api/hr-interviews/{quote(token, safe="")}/complete',
        json={'conversation': [{'speaker': 'hr', 'text': 'Hello, can you hear me?'}]},
    )
    assert res.status_code == 400


def test_complete_rejects_empty_or_oversized_conversation_turn(monkeypatch):
    _, _, applicant, _, _, token = _setup_hr_candidate(monkeypatch)
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: FakeUrlResponse({'name': 'auth_tokens/ephemeral-bad'}),
    )
    assert applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True}).status_code == 200

    res_empty = applicant.post(
        f'/api/hr-interviews/{quote(token, safe="")}/complete',
        json={'conversation': [{'speaker': 'candidate', 'text': '   '}]},
    )
    assert res_empty.status_code == 400

    res_huge = applicant.post(
        f'/api/hr-interviews/{quote(token, safe="")}/complete',
        json={'conversation': [{'speaker': 'candidate', 'text': 'x' * 12001}]},
    )
    assert res_huge.status_code == 400


def test_complete_preserves_legacy_transcript_compatibility(monkeypatch):
    app, _, applicant, _, application, token = _setup_hr_candidate(monkeypatch)
    monkeypatch.setattr(
        'swifthire.hr_rounds.routes.urlopen',
        lambda req, timeout=15: FakeUrlResponse({'name': 'auth_tokens/ephemeral-legacy'}),
    )
    assert applicant.post(f'/api/hr-interviews/{quote(token, safe="")}/session', json={'consent': True}).status_code == 200
    monkeypatch.setattr(
        'swifthire.ai.cloud_provider.CloudModelProvider.complete',
        lambda self, **kwargs: {
            'score': 80,
            'summary': 'Solid answers.',
            'recommendation': 'strong_fit',
            'criteria': [{'name': 'Communication', 'score': 80, 'evidence': 'Clear responses.'}],
        },
    )

    res = applicant.post(
        f'/api/hr-interviews/{quote(token, safe="")}/complete',
        json={'transcript': [{'answer': 'One'}, {'answer': 'Two'}, {'answer': 'Three'}]},
    )
    assert res.status_code == 200
    with app.app_context():
        stored = get_application_service().get_by_id(application['id'])
        assert len(stored.hr_round['answers']) == 3
