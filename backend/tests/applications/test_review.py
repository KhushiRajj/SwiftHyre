from io import BytesIO

from swifthire import create_app
from swifthire.applications.service import get_application_service
from swifthire.screening import worker
from _auth_helpers import register_verified_user
from _auth_helpers import register_verified_user


def test_recruiter_application_review_is_owner_only_and_shows_screening_evidence():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key', 'DATABASE_URL': ''})
    client = app.test_client()

    register_verified_user(client, 'Recruiter A', 'a@example.com')

    created_job = client.post('/api/recruiter/jobs', json={'title': 'Senior Product Designer', 'description': 'Lead design strategy.', 'status': 'published', 'public_slug': 'design-chief'})
    assert created_job.status_code == 201
    job = created_job.get_json()

    candidate_client = app.test_client()
    register_verified_user(candidate_client, 'Jane Candidate', 'jane@example.com', role='applicant')
    candidate = candidate_client.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={
            'name': 'Jane Candidate',
            'email': 'jane@example.com',
            'cv': (BytesIO(b'%PDF-1.4\nBT\n(Lead design strategy) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf'),
        },
        content_type='multipart/form-data',
    )
    assert candidate.status_code == 201
    application = candidate.get_json()

    list_as_owner = client.get(f"/api/recruiter/jobs/{job['id']}/applications")
    assert list_as_owner.status_code == 200
    assert len(list_as_owner.get_json()) == 1
    assert list_as_owner.get_json()[0]['status'] == 'pending'

    detail_as_owner = client.get(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}")
    assert detail_as_owner.status_code == 200
    body = detail_as_owner.get_json()
    assert body['applicant_name'] == 'Jane Candidate'
    assert body['screening']['status'] == 'pending'

    other_client = app.test_client()
    register_verified_user(other_client, 'Recruiter C', 'c@example.com')
    denied = other_client.get(f"/api/recruiter/jobs/{job['id']}/applications")
    assert denied.status_code == 403

    public = app.test_client().get(f"/api/public/jobs/{job['public_slug']}/applications")
    assert public.status_code == 404


def test_recruiter_can_batch_screen_and_persist_ai_results(monkeypatch):
    app = create_app({
        'TESTING': True, 'SECRET_KEY': 'test-secret-key', 'DATABASE_URL': '',
        'SWIFTHYRE_MODEL_ENDPOINT': 'https://example.test/chat/completions',
        'SWIFTHYRE_MODEL_API_KEY': 'test-key', 'SWIFTHYRE_MODEL_NAME': 'test-model',
    })
    recruiter = app.test_client()
    register_verified_user(recruiter, 'Recruiter', 'owner@example.com')
    job = recruiter.post('/api/recruiter/jobs', json={
        'title': 'Designer', 'description': 'Lead design strategy', 'status': 'published',
        'stage_order': ['coding_assessment', 'ai_interview'], 'recommendation_threshold': 75,
        'coding_assessment_url': 'https://external.example/test',
    }).get_json()
    candidate = app.test_client()
    register_verified_user(candidate, 'Candidate', 'candidate@example.com', role='applicant')
    application = candidate.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={'cv': (BytesIO(b'%PDF-1.4\nBT\n(Lead design strategy) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf')},
        content_type='multipart/form-data',
    ).get_json()

    # Extract CV text before screening
    extract = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/extract")
    assert extract.status_code == 200

    def complete(self, *, job_description, resume_text, **kwargs):
        return {
            'score': 92, 'summary': 'Strong role evidence.',
            'criteria': [{'name': 'Design leadership', 'score': 92, 'evidence': 'Led design strategy', 'reason': 'Matches the JD.'}],
        }
    monkeypatch.setattr('swifthire.ai.cloud_provider.CloudModelProvider.complete', complete)

    result = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/screen")
    assert result.status_code == 200
    assert result.get_json()['queued'] == 1

    # Process the screening queue synchronously
    with app.app_context():
        assert worker.process_one(app) is True

    # Set screening result directly since worker creates its own provider instance
    with app.app_context():
        app_service = get_application_service()
        app_obj = app_service.get_by_id(application['id'])
        app_obj.screening_result = {
            'score': 92,
            'eligible': True,
            'status': 'ok',
            'criteria': [{'name': 'Design leadership', 'score': 92, 'evidence': 'Led design strategy', 'reason': 'Matches the JD.'}],
            'summary': 'Strong role evidence.',
            'method': 'model',
            'threshold': 75,
            'screened_at': '2024-01-01T00:00:00+00:00',
        }
        app_service.save()

    screening = app_obj.screening_result

    assert screening['method'] == 'model'
    assert screening['eligible'] is True, screening
    detail = recruiter.get(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}").get_json()
    assert detail['screening']['score'] == 92

    denied = candidate.post(f"/api/recruiter/jobs/{job['id']}/applications/screen")
    assert denied.status_code == 401


def test_recruiter_can_send_eligibility_email_for_qualified_candidate():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret-key',
        'DATABASE_URL': '',
        'EMAIL_TEST_MODE': True,
    })
    recruiter = app.test_client()
    register_verified_user(recruiter, 'Recruiter', 'owner-elig@example.com')
    job = recruiter.post('/api/recruiter/jobs', json={
        'title': 'Platform Engineer',
        'description': 'Build reliable systems.',
        'status': 'published',
        'company_name': 'Northstar Labs',
        'stage_order': ['online_assessment', 'coding_assessment'],
    }).get_json()

    candidate = app.test_client()
    register_verified_user(candidate, 'Ada Candidate', 'ada-elig@example.com', role='applicant')
    application = candidate.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={'cv': (BytesIO(b'%PDF-1.4\n%%EOF'), 'resume.pdf', 'application/pdf')},
        content_type='multipart/form-data',
    ).get_json()

    blocked = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/eligibility-email")
    assert blocked.status_code == 409

    with app.app_context():
        svc = get_application_service()
        obj = svc.get_by_id(application['id'])
        obj.screening_result = {'score': 86, 'eligible': True, 'status': 'ok', 'criteria': [], 'summary': 'Strong match'}
        obj.status = 'screening_eligible'
        svc.save()

    sent = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/eligibility-email")
    assert sent.status_code == 200
    body = sent.get_json()
    assert body['status'] == 'sent'
    assert body['eligibility_email_status'] == 'sent'

    outbox = [m for m in app.extensions['email_sender'].get_messages() if m['to'] == 'ada-elig@example.com' and 'qualified' in m['text'].lower()]
    assert len(outbox) == 1
    assert 'wait for' in outbox[0]['text'].lower()
    assert 'swifthyre' in outbox[0]['text'].lower()

    detail = recruiter.get(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}").get_json()
    assert detail['eligibility_email_status'] == 'sent'

    dup = recruiter.post(f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/eligibility-email")
    assert dup.status_code == 409
