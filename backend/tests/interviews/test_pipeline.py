from io import BytesIO

from swifthire import create_app
from swifthire.notifications.base import SendResult
from _auth_helpers import register_verified_user


class FakeEmailSender:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, text, idempotency_key):
        self.sent.append((to, subject, text, idempotency_key))
        return SendResult(status='sent', message_id=f'msg-{len(self.sent)}')


def test_complete_resume_external_coding_and_agent_interview_pipeline(monkeypatch):
    app = create_app({
        'TESTING': True, 'SECRET_KEY': 'pipeline-secret', 'DATABASE_URL': '',
        'FRONTEND_BASE_URL': 'http://localhost:5173',
        'SWIFTHYRE_MODEL_ENDPOINT': 'https://example.test/chat/completions',
        'SWIFTHYRE_MODEL_API_KEY': 'test-key', 'SWIFTHYRE_MODEL_NAME': 'test-model',
    })
    sender = FakeEmailSender()
    app.extensions['email_sender'] = sender
    recruiter = app.test_client()
    register_verified_user(recruiter, 'Hiring Manager', 'recruiter@example.com')
    job = recruiter.post('/api/recruiter/jobs', json={
        'title': 'Product Engineer',
        'description': 'Build reliable product software. Own delivery and communicate tradeoffs.',
        'status': 'published',
        'stage_order': ['coding_assessment', 'ai_interview'],
        'recommendation_threshold': 75,
        'coding_assessment_url': 'https://external.example/assessment/123',
    }).get_json()
    applicant = app.test_client()
    register_verified_user(applicant, 'Jordan Candidate', 'jordan@example.com', role='applicant')
    application = applicant.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={'cv': (BytesIO(b'%PDF-1.4\nBT\n(Built delivery platform project) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf')},
        content_type='multipart/form-data',
    ).get_json()

    question_number = {'value': 0}
    def model(self, *, job_description, resume_text, **kwargs):
        task = kwargs.get('task')
        if task == 'interview_question':
            question_number['value'] += 1
            return {'question': f"Question {question_number['value']}: explain a project decision and its impact."}
        if task == 'interview_evaluation':
            assert len(kwargs['history']) == 5
            return {
                'score': 88, 'summary': 'Clear project evidence and thoughtful tradeoffs.',
                'recommendation': 'strong_fit',
                'criteria': [{'name': 'Ownership', 'score': 90, 'evidence': 'Explained end-to-end delivery.'}],
            }
        return {
            'score': 90, 'summary': 'Strong project and delivery match.',
            'criteria': [{'name': 'Product delivery', 'score': 90, 'evidence': 'Built a delivery platform.', 'reason': 'Directly relevant evidence.'}],
        }
    monkeypatch.setattr('swifthire.ai.cloud_provider.CloudModelProvider.complete', model)

    extract = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/extract")
    assert extract.status_code == 200

    screened = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/screen")
    assert screened.status_code == 200
    assert screened.get_json()['results'][0]['screening']['status'] == 'queued'

    # Process the screening queue synchronously
    from swifthire.screening import worker
    from swifthire.applications.service import get_application_service
    with app.app_context():
        assert worker.process_one(app) is True

    # Set screening result directly since worker creates its own provider instance
    with app.app_context():
        app_service = get_application_service()
        app_obj = app_service.get_by_id(application['id'])
        app_obj.screening_result = {
            'score': 90,
            'eligible': True,
            'status': 'ok',
            'criteria': [{'name': 'Product delivery', 'score': 90, 'evidence': 'Built a delivery platform.', 'reason': 'Directly relevant evidence.'}],
            'summary': 'Strong project and delivery match.',
            'method': 'model',
            'threshold': 75,
            'screened_at': '2024-01-01T00:00:00+00:00',
        }
        app_service.save()

    # Advance from online_assessment to coding_assessment
    advance = recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment'},
    )
    assert advance.status_code == 201

    shortlist = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/shortlist")
    assert shortlist.status_code == 200
    assert 'external.example/assessment/123' in sender.sent[-1][2]
    code_result = recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/coding-result",
        json={'score': 85, 'summary': 'Passed external engineering assessment.'},
    )
    assert code_result.status_code == 200

    # Advance from coding_assessment to ai_interview
    advance2 = recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment'},
    )
    assert advance2.status_code == 201

    invited = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/interview-invite")
    assert invited.status_code == 200
    sender = app.extensions['email_sender']
    first_link = [message[2].splitlines()[-1] for message in sender.sent if 'AI interview' in message[1]][-1]
    resent = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/interview-invite")
    assert resent.status_code == 200
    invite_messages = [message for message in sender.sent if 'AI interview' in message[1]]
    assert len(invite_messages) == 2
    assert invite_messages[-1][2].splitlines()[-1] == first_link
    from swifthire.interviews.service import get_interview_service
    with app.app_context():
        assert len(get_interview_service().list_for_application(application['id'])) == 1
    interview_url = sender.sent[-1][2].splitlines()[-1]
    token = interview_url.rsplit('/', 1)[-1]

    for index in range(5):
        state = applicant.get(f'/api/interviews/{token}').get_json()
        assert state['question_number'] == index + 1
        assert 'project' in state['question']
        answer = applicant.post(f'/api/interviews/{token}/answer', json={'answer': f"I owned the project decision for step {index + 1}."})
        assert answer.status_code == 200
    assert answer.get_json()['status'] == 'completed'
    assert answer.get_json()['result']['score'] == 88
    assert applicant.get(f'/api/interviews/{token}').get_json()['status'] == 'completed'

    dashboard = recruiter.get(f"/api/recruiter/jobs/{job['id']}/dashboard").get_json()
    candidate = dashboard['candidates'][0]
    ai_stage = next(item for item in candidate['stage_results'] if item['stage_key'] == 'ai_interview')
    assert ai_stage['score'] == 88
    selected = recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/decisions",
        json={'decision': 'advance', 'expected_stage': 'ai_interview'},
    )
    assert selected.status_code == 201
    assert app.extensions['application_service'].get_by_id(application['id']).status == 'accepted'


def test_end_to_end_cv_screening_playlogix_ai_interview_and_decision(monkeypatch):
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'pipeline-secret',
        'DATABASE_URL': '',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
        'PLAYLOGIX_WEBHOOK_SECRET': 'whsec-e2e',
        'FRONTEND_BASE_URL': 'http://localhost:5173',
        'SWIFTHYRE_MODEL_ENDPOINT': 'https://example.test/chat/completions',
        'SWIFTHYRE_MODEL_API_KEY': 'test-key',
        'SWIFTHYRE_MODEL_NAME': 'test-model',
    })
    recruiter = app.test_client()
    register_verified_user(recruiter, 'Hiring Manager', 'recruiter-e2e@example.com')

    # Job uses Playlogix (no static coding_assessment_url required) + AI interview + HR round
    job_resp = recruiter.post('/api/recruiter/jobs', json={
        'title': 'Senior Backend Engineer',
        'description': 'Build distributed Python systems and REST APIs.',
        'status': 'published',
        'stage_order': ['online_assessment', 'coding_assessment', 'ai_interview', 'hr_round'],
        'recommendation_threshold': 75,
        'coding_assessment_url': '',
    })
    assert job_resp.status_code == 201
    job = job_resp.get_json()

    applicant = app.test_client()
    register_verified_user(applicant, 'Ada Lovelace', 'ada@example.com', role='applicant')
    app_resp = applicant.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={'cv': (BytesIO(b'%PDF-1.4\nBT\n(Built Python distributed systems and APIs) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf')},
        content_type='multipart/form-data',
    )
    assert app_resp.status_code == 201
    application_id = app_resp.get_json()['id']

    question_number = {'value': 0}

    def model(self, *, job_description, resume_text, **kwargs):
        task = kwargs.get('task')
        if task == 'interview_question':
            question_number['value'] += 1
            return {'question': f"Question {question_number['value']}: walk through your distributed Python API design."}
        if task == 'interview_evaluation':
            assert len(kwargs['history']) == 5
            return {
                'score': 90,
                'summary': 'Excellent system design depth and clear ownership.',
                'recommendation': 'strong_fit',
                'criteria': [{'name': 'System Design', 'score': 90, 'evidence': 'Explained API scaling and tradeoffs.'}],
            }
        if task == 'hr_round_questions':
            return {
                'questions': [
                    {'question': 'Tell me about a cross-team conflict.', 'competency': 'Collaboration'},
                    {'question': 'How do you mentor junior engineers?', 'competency': 'Leadership'},
                    {'question': 'What motivates your next role?', 'competency': 'Motivation'},
                ]
            }
        if task == 'hr_round_evaluation':
            return {
                'score': 88,
                'summary': 'Strong leadership and collaboration.',
                'recommendation': 'strong_fit',
                'criteria': [{'name': 'Leadership', 'score': 88, 'evidence': 'Clear mentoring examples.'}],
            }
        return {
            'score': 91,
            'summary': 'Strong backend systems match.',
            'criteria': [{'name': 'Python APIs', 'score': 91, 'evidence': 'Built distributed Python APIs.', 'reason': 'Matches JD.'}],
        }

    monkeypatch.setattr('swifthire.ai.cloud_provider.CloudModelProvider.complete', model)

    # 1. CV Extraction + Screening
    assert recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/extract").status_code == 200
    screen_resp = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/screen")
    assert screen_resp.status_code == 200
    assert screen_resp.get_json()['queued'] == 1

    from swifthire.screening import worker
    with app.app_context():
        assert worker.process_one(app) is True

    # Reading the application syncs the completed screening queue item
    detail = recruiter.get(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}")
    assert detail.status_code == 200
    assert detail.get_json()['screening']['eligible'] is True

    # 2. Advance CV screening -> Coding (Playlogix)
    adv_coding = recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment', 'idempotency_key': 'e2e-adv-1'},
    )
    assert adv_coding.status_code == 201

    # 3. Invite Playlogix assessment & verify email sent
    plx_invite = recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium', 'dsa_count': 2, 'aptitude': True},
    )
    assert plx_invite.status_code == 200
    plx_body = plx_invite.get_json()
    assert plx_body['status'] == 'sent'
    provider_assessment_id = plx_body['playlogix_assessment']['provider_assessment_id']

    outbox = app.extensions['email_sender'].get_messages()
    assert any(plx_body['playlogix_assessment']['assessment_link'] in msg['text'] for msg in outbox)

    # 4. Playlogix webhook delivers completed score (and retry is deduplicated)
    webhook_client = app.test_client()
    wh_resp = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={
            'provider_assessment_id': provider_assessment_id,
            'candidate_id': application_id,
            'status': 'completed',
            'score': 86,
            'dsa_score': 90,
            'aptitude_score': 82,
            'summary': 'Solved 2/2 DSA problems cleanly.',
        },
        headers={'X-Playlogix-Secret': 'whsec-e2e'},
    )
    assert wh_resp.status_code == 200
    assert wh_resp.get_json()['status'] == 'coding_completed'

    wh_dup = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={'provider_assessment_id': provider_assessment_id, 'candidate_id': application_id, 'score': 86},
        headers={'X-Playlogix-Secret': 'whsec-e2e'},
    )
    assert wh_dup.status_code == 200
    assert wh_dup.get_json()['duplicate'] is True

    # 5. Advance Coding -> AI Interview
    adv_ai = recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment', 'idempotency_key': 'e2e-adv-2'},
    )
    assert adv_ai.status_code == 201

    # 6. Agentic AI Interview invite + 5-turn Q&A
    ai_invite = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/interview-invite")
    assert ai_invite.status_code == 200
    interview_msg = [m for m in app.extensions['email_sender'].get_messages() if 'AI interview' in m['subject']][-1]
    token = interview_msg['text'].splitlines()[-1].rsplit('/', 1)[-1]

    for idx in range(5):
        state = applicant.get(f'/api/interviews/{token}').get_json()
        assert state['question_number'] == idx + 1
        ans = applicant.post(f'/api/interviews/{token}/answer', json={'answer': f'Detailed architecture response {idx + 1}.'})
        assert ans.status_code == 200
    assert ans.get_json()['status'] == 'completed'
    assert ans.get_json()['result']['score'] == 90

    # 7. Dashboard shows Playlogix + AI Interview results, advance to HR round -> Evaluate -> Accept
    dash = recruiter.get(f"/api/recruiter/jobs/{job['id']}/dashboard").get_json()
    cand = dash['candidates'][0]
    coding_stage = next(s for s in cand['stage_results'] if s['stage_key'] == 'coding_assessment')
    ai_stage = next(s for s in cand['stage_results'] if s['stage_key'] == 'ai_interview')
    assert coding_stage['score'] == 86
    assert ai_stage['score'] == 90

    assert recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'ai_interview', 'idempotency_key': 'e2e-adv-3'},
    ).status_code == 201

    assert recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/hr-round/prepare").status_code == 201
    assert recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/hr-round/evaluate",
        json={'answers': [{'answer': 'Collaborated closely.'}, {'answer': 'Mentored 3 engineers.'}, {'answer': 'High ownership.'}]},
    ).status_code == 200

    final = recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'hr_round', 'idempotency_key': 'e2e-adv-final'},
    )
    assert final.status_code == 201
    assert app.extensions['application_service'].get_by_id(application_id).status == 'accepted'


def test_ai_interview_invite_works_when_job_has_no_coding_stage(monkeypatch):
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'no-coding-secret',
        'EMAIL_TEST_MODE': True,
        'SWIFTHYRE_MODEL_ENDPOINT': 'https://example.test/chat/completions',
        'SWIFTHYRE_MODEL_API_KEY': 'test-key',
        'SWIFTHYRE_MODEL_NAME': 'test-model',
    })
    recruiter = app.test_client()
    register_verified_user(recruiter, 'Hiring Manager', 'recruiter-nocode@example.com')

    job = recruiter.post('/api/recruiter/jobs', json={
        'title': 'Product Manager',
        'description': 'Own product roadmap.',
        'status': 'published',
        'stage_order': ['online_assessment', 'ai_interview'],
        'recommendation_threshold': 75,
    }).get_json()

    applicant = app.test_client()
    register_verified_user(applicant, 'Sam Applicant', 'sam@example.com', role='applicant')
    application = applicant.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={'cv': (BytesIO(b'%PDF-1.4\nBT\n(Owned product roadmap) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf')},
        content_type='multipart/form-data',
    ).get_json()

    from swifthire.applications.service import get_application_service
    with app.app_context():
        svc = get_application_service()
        obj = svc.get_by_id(application['id'])
        obj.screening_result = {'score': 85, 'eligible': True, 'status': 'ok', 'criteria': [], 'summary': 'Strong PM'}
        svc.save()

    assert recruiter.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment', 'idempotency_key': 'nc-adv'},
    ).status_code == 201

    monkeypatch.setattr(
        'swifthire.ai.cloud_provider.CloudModelProvider.complete',
        lambda self, **kwargs: {'question': 'Walk through a product launch you led from discovery to release.'},
    )
    invited = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/interview-invite")
    assert invited.status_code == 200

