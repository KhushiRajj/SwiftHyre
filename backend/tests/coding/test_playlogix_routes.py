from io import BytesIO

from swifthire import create_app
from swifthire.applications.service import get_application_service
from swifthire.coding.playlogix import PlaylogixClient
from swifthire.notifications.base import SendResult
from _auth_helpers import register_verified_user


class _FailingEmailSender:
    def send(self, to: str, subject: str, text: str, idempotency_key: str) -> SendResult:
        return SendResult(status='failed', error='SMTP unavailable')


def _setup_job_and_application(app, recruiter_client, *, stage_order=None, recommendation_threshold=75):
    stages = stage_order or ['online_assessment', 'coding_assessment', 'ai_interview']
    job_resp = recruiter_client.post('/api/recruiter/jobs', json={
        'title': 'Backend Engineer',
        'description': 'Build reliable backend services.',
        'status': 'published',
        'public_slug': 'backend-engineer',
        'stage_order': stages,
        'recommendation_threshold': recommendation_threshold,
    })
    assert job_resp.status_code == 201
    job = job_resp.get_json()

    candidate_client = app.test_client()
    register_verified_user(candidate_client, 'Jane Candidate', 'jane@example.com', role='applicant')
    app_resp = candidate_client.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={
            'name': 'Jane Candidate',
            'email': 'jane@example.com',
            'cv': (BytesIO(b'%PDF-1.4\nBT\n(Resume) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf'),
        },
        content_type='multipart/form-data',
    )
    assert app_resp.status_code == 201
    application_id = app_resp.get_json()['id']

    with app.app_context():
        app_service = get_application_service()
        application = app_service.get_by_id(application_id)
        assert application is not None
        application.screening_result = {'score': 88, 'eligible': True, 'status': 'ok', 'criteria': [], 'summary': 'Strong match'}
        application.status = 'screening_eligible'
        app_service.save()

    advance_resp = recruiter_client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment', 'idempotency_key': 'adv-1'},
    )
    assert advance_resp.status_code == 201
    return job, application_id


def test_create_job_allows_empty_coding_url_when_playlogix_mode_set():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret', 'PLAYLOGIX_MODE': 'mock'})
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')

    resp = client.post('/api/recruiter/jobs', json={
        'title': 'Platform Engineer',
        'description': 'Build platform services.',
        'status': 'published',
        'stage_order': ['online_assessment', 'coding_assessment', 'ai_interview'],
        'coding_assessment_url': '',
    })
    assert resp.status_code == 201
    job_data = resp.get_json()
    assert job_data['stage_order'] == ['online_assessment', 'coding_assessment', 'ai_interview']

    patched = client.patch(f"/api/recruiter/jobs/{job_data['id']}", json={
        'stage_order': ['online_assessment', 'coding_assessment', 'coding_assessment_2', 'ai_interview'],
        'coding_assessment_url': '',
    })
    assert patched.status_code == 200
    assert patched.get_json()['stage_order'] == ['online_assessment', 'coding_assessment', 'coding_assessment_2', 'ai_interview']


def test_playlogix_assessment_creates_link_and_emails_candidate():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(app, client)

    resp = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'hard', 'dsa_count': 3, 'aptitude': False},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['status'] == 'sent'
    assessment = body['playlogix_assessment']
    assert assessment['status'] == 'invited'
    assert assessment['provider_assessment_id'].startswith('plx-')
    assert assessment['assessment_link'].startswith('https://playlogix.mock/assessment/')
    assert assessment['difficulty_level'] == 'hard'
    assert assessment['dsa_count'] == 3
    assert assessment['aptitude'] is False

    outbox = [m for m in app.extensions['email_sender'].get_messages() if m['to'] == 'jane@example.com' and 'Coding assessment' in m['subject']]
    assert len(outbox) == 1
    assert 'Coding assessment 1' in outbox[0]['subject']
    assert 'Coding Assessment 1' in outbox[0]['text']
    assert 'cid:swifthire-logo' in outbox[0].get('html', '')
    assert assessment['assessment_link'] in outbox[0]['text']

    detail = client.get(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}")
    assert detail.status_code == 200
    detail_json = detail.get_json()
    assert detail_json['shortlist_email_status'] == 'sent'
    assert detail_json['status'] == 'shortlisted'
    assert detail_json['playlogix_assessment']['provider_assessment_id'] == assessment['provider_assessment_id']
    assert detail_json['playlogix_assessments']['coding_assessment']['provider_assessment_id'] == assessment['provider_assessment_id']


def test_playlogix_assessment_email_failure_and_retry_reuses_existing_link(monkeypatch):
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(app, client)

    working_sender = app.extensions['email_sender']
    app.extensions['email_sender'] = _FailingEmailSender()

    create_calls = []
    original_create = PlaylogixClient.create_assessment

    def spy_create(self, **kwargs):
        create_calls.append(kwargs)
        return original_create(self, **kwargs)

    monkeypatch.setattr(PlaylogixClient, 'create_assessment', spy_create)

    first = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium', 'dsa_count': 2, 'aptitude': True},
    )
    assert first.status_code == 200
    first_body = first.get_json()
    assert first_body['status'] == 'failed'
    assert first_body['error'] == 'SMTP unavailable'
    assert first_body['playlogix_assessment']['status'] == 'email_failed'
    first_link = first_body['playlogix_assessment']['assessment_link']
    assert len(create_calls) == 1

    # Restore working sender and retry; create_assessment must NOT be called again
    app.extensions['email_sender'] = working_sender
    retry = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium', 'dsa_count': 2, 'aptitude': True},
    )
    assert retry.status_code == 200
    retry_body = retry.get_json()
    assert retry_body['status'] == 'sent'
    assert retry_body['playlogix_assessment']['status'] == 'invited'
    assert retry_body['playlogix_assessment']['assessment_link'] == first_link
    assert len(create_calls) == 1

    outbox = [m for m in working_sender.get_messages() if m['to'] == 'jane@example.com' and 'Coding assessment' in m['subject']]
    assert len(outbox) == 1
    assert first_link in outbox[0]['text']


def test_playlogix_assessment_returns_409_when_already_invited():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(app, client)

    first = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium'},
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium'},
    )
    assert second.status_code == 409


def test_playlogix_sync_and_coding_assessment_2_workflow_gating():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(
        app,
        client,
        stage_order=['online_assessment', 'coding_assessment', 'coding_assessment_2', 'ai_interview'],
        recommendation_threshold=75,
    )

    # Round 1: invite + sync + advance to coding_assessment_2
    invite_r1 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium', 'dsa_count': 2, 'aptitude': True},
    )
    assert invite_r1.status_code == 200

    sync_r1 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={'mock_score': 82},
    )
    assert sync_r1.status_code == 200
    sync_r1_body = sync_r1.get_json()
    assert sync_r1_body['status'] == 'coding_completed'
    assert sync_r1_body['external_coding_result']['score'] == 82
    assert sync_r1_body['external_coding_result']['provider'] == 'playlogix'
    assert sync_r1_body['playlogix_assessment']['status'] == 'completed'
    assert 'synced_at' in sync_r1_body['playlogix_assessment']

    adv_r1 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment', 'idempotency_key': 'adv-r1'},
    )
    assert adv_r1.status_code == 201

    # Round 2: advancing BEFORE Round 2 is synced must fail (Round 1 score must not carry over)
    blocked_before_sync = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment_2', 'idempotency_key': 'adv-r2-nosync'},
    )
    assert blocked_before_sync.status_code == 409

    # Round 2: invite + low sync blocks advancing
    invite_r2 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'hard', 'dsa_count': 3, 'aptitude': False},
    )
    assert invite_r2.status_code == 200

    sync_r2_low = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={'mock_score': 50},
    )
    assert sync_r2_low.status_code == 200
    assert sync_r2_low.get_json()['status'] == 'coding_not_passed'

    blocked_r2 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment_2', 'idempotency_key': 'adv-r2-fail'},
    )
    assert blocked_r2.status_code == 409

    # Now update round 2 with passing score 82 via sync
    sync_r2_pass = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={'mock_score': 82},
    )
    assert sync_r2_pass.status_code == 200
    assert sync_r2_pass.get_json()['status'] == 'coding_completed'

    with app.app_context():
        stored_app = get_application_service().get_by_id(application_id)
        assert stored_app.external_coding_results['coding_assessment']['score'] == 82
        assert stored_app.external_coding_results['coding_assessment_2']['score'] == 82

    adv_r2 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment_2', 'idempotency_key': 'adv-r2-pass'},
    )
    assert adv_r2.status_code == 201
    with app.app_context():
        assert get_application_service().get_by_id(application_id).current_stage == 'ai_interview'


def test_playlogix_routes_auth_and_preconditions():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter A', 'a@example.com')

    # Unauthenticated -> 401
    anon_client = app.test_client()
    assert anon_client.post('/api/recruiter/jobs/j1/applications/a1/playlogix/assessment', json={}).status_code == 401
    assert anon_client.post('/api/recruiter/jobs/j1/applications/a1/playlogix/sync', json={}).status_code == 401

    job, application_id = _setup_job_and_application(app, client)

    # Wrong recruiter -> 403
    other_client = app.test_client()
    register_verified_user(other_client, 'Recruiter B', 'b@example.com')
    assert other_client.post(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment", json={}).status_code == 403
    assert other_client.post(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync", json={}).status_code == 403

    # Sync before assessment exists -> 409
    assert client.post(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync", json={}).status_code == 409

    # Outside coding_assessment / coding_assessment_2 -> 409
    with app.app_context():
        app_service = get_application_service()
        stored = app_service.get_by_id(application_id)
        stored.current_stage = 'online_assessment'
        app_service.save()
    assert client.post(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment", json={}).status_code == 409
    assert client.post(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync", json={}).status_code == 409

    # Accepted/rejected -> 409
    with app.app_context():
        app_service = get_application_service()
        stored = app_service.get_by_id(application_id)
        stored.current_stage = 'coding_assessment'
        stored.status = 'rejected'
        app_service.save()
    assert client.post(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment", json={}).status_code == 409
    assert client.post(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync", json={}).status_code == 409


def test_playlogix_routes_validation_and_live_provider_errors():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'live',
        'PLAYLOGIX_BASE_URL': '',
        'PLAYLOGIX_API_KEY': '',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(app, client)

    # 400 validation errors
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'extreme'},
    ).status_code == 400
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'dsa_count': 0},
    ).status_code == 400
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'dsa_count': True},
    ).status_code == 400
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'aptitude': 'yes'},
    ).status_code == 400

    # Live mode missing config -> PlaylogixError -> 502 (no assessment fabricated)
    live_err = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium'},
    )
    assert live_err.status_code == 502

    # Seed an assessment so we can test /sync 400 validation and 502 live-mode error
    with app.app_context():
        app_service = get_application_service()
        stored = app_service.get_by_id(application_id)
        stored.playlogix_assessments = {
            'coding_assessment': {
                'provider': 'playlogix',
                'stage': 'coding_assessment',
                'provider_assessment_id': 'plx-live-1',
                'assessment_link': 'https://playlogix.example/a/plx-live-1',
                'status': 'invited',
            }
        }
        stored.playlogix_assessment = stored.playlogix_assessments['coding_assessment']
        app_service.save()

    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={'mock_score': 101},
    ).status_code == 400
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={'mock_score': False},
    ).status_code == 400

    sync_err = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={},
    )
    assert sync_err.status_code == 502
    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.external_coding_result is None
        assert stored.external_coding_results is None


def test_playlogix_webhook_json_updates_application_and_status():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
        'PLAYLOGIX_WEBHOOK_SECRET': 'whsec-123',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(app, client, recommendation_threshold=75)

    invite = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium'},
    )
    assert invite.status_code == 200
    provider_assessment_id = invite.get_json()['playlogix_assessment']['provider_assessment_id']

    webhook_client = app.test_client()
    resp = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={
            'provider_assessment_id': provider_assessment_id,
            'candidate_id': application_id,
            'score': 88,
            'summary': 'Strong DSA and clean code.',
            'details': {'dsa_score': 90, 'aptitude_score': 85},
        },
        headers={'X-Playlogix-Secret': 'whsec-123'},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['status'] == 'coding_completed'
    assert body['external_coding_result']['score'] == 88
    assert body['external_coding_result']['provider'] == 'playlogix'
    assert body['external_coding_result']['raw_format'] == 'json'

    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.status == 'coding_completed'
        assert stored.external_coding_result['score'] == 88
        assert stored.external_coding_results['coding_assessment']['score'] == 88
        assert stored.playlogix_assessment['status'] == 'completed'
        assert 'synced_at' in stored.playlogix_assessment
        assert stored.playlogix_assessments['coding_assessment']['status'] == 'completed'


def test_playlogix_webhook_soap_updates_application_and_status():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
        'PLAYLOGIX_WEBHOOK_SECRET': 'whsec-soap',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(app, client, recommendation_threshold=75)

    invite = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'hard'},
    )
    assert invite.status_code == 200
    provider_assessment_id = invite.get_json()['playlogix_assessment']['provider_assessment_id']

    soap_xml = f"""<?xml version="1.0" encoding="utf-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
  <soapenv:Body>
    <PlaylogixResult>
      <ProviderAssessmentId>{provider_assessment_id}</ProviderAssessmentId>
      <CandidateId>{application_id}</CandidateId>
      <Score>60</Score>
      <Summary>Needs improvement on edge cases.</Summary>
      <DsaScore>55</DsaScore>
    </PlaylogixResult>
  </soapenv:Body>
</soapenv:Envelope>"""

    webhook_client = app.test_client()
    resp = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        data=soap_xml,
        content_type='text/xml; charset=utf-8',
        headers={'Authorization': 'Bearer whsec-soap'},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['status'] == 'coding_not_passed'
    assert body['external_coding_result']['score'] == 60
    assert body['external_coding_result']['raw_format'] == 'soap'
    assert body['external_coding_result']['details']['dsa_score'] == 55

    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.status == 'coding_not_passed'
        assert stored.external_coding_result['score'] == 60
        assert stored.external_coding_results['coding_assessment']['score'] == 60
        assert stored.playlogix_assessment['status'] == 'completed'


def test_playlogix_webhook_rejects_unsafe_xml():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'PLAYLOGIX_MODE': 'mock',
        'PLAYLOGIX_WEBHOOK_SECRET': 'whsec-123',
    })
    webhook_client = app.test_client()

    doctype_xml = """<?xml version="1.0"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<PlaylogixResult><Score>90</Score></PlaylogixResult>"""
    resp = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        data=doctype_xml,
        content_type='application/xml',
        headers={'X-Playlogix-Secret': 'whsec-123'},
    )
    assert resp.status_code == 400

    entity_xml = """<PlaylogixResult><!ENTITY test "abc"><Score>90</Score></PlaylogixResult>"""
    resp2 = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        data=entity_xml,
        content_type='text/xml',
        headers={'X-Playlogix-Secret': 'whsec-123'},
    )
    assert resp2.status_code == 400


def test_playlogix_webhook_secret_enforcement():
    # Configured secret: missing or wrong header -> 401
    app_with_secret = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'PLAYLOGIX_MODE': 'mock',
        'PLAYLOGIX_WEBHOOK_SECRET': 'expected-secret',
    })
    client = app_with_secret.test_client()
    assert client.post('/api/public/coding/playlogix/webhook', json={'score': 80}).status_code == 401
    assert client.post(
        '/api/public/coding/playlogix/webhook',
        json={'score': 80},
        headers={'X-Playlogix-Secret': 'wrong-secret'},
    ).status_code == 401
    assert client.post(
        '/api/public/coding/playlogix/webhook',
        json={'score': 80},
        headers={'Authorization': 'Bearer wrong-secret'},
    ).status_code == 401

    # Live mode with empty secret -> 401
    app_live_no_secret = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'PLAYLOGIX_MODE': 'live',
        'PLAYLOGIX_WEBHOOK_SECRET': '',
    })
    live_client = app_live_no_secret.test_client()
    assert live_client.post('/api/public/coding/playlogix/webhook', json={'score': 80}).status_code == 401


def test_playlogix_webhook_stale_stage_guard():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
        'PLAYLOGIX_WEBHOOK_SECRET': 'whsec-stale',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(
        app,
        client,
        stage_order=['online_assessment', 'coding_assessment', 'coding_assessment_2', 'ai_interview'],
        recommendation_threshold=75,
    )

    invite_r1 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium'},
    )
    assert invite_r1.status_code == 200
    r1_assessment_id = invite_r1.get_json()['playlogix_assessment']['provider_assessment_id']

    # Complete round 1 via sync and advance to coding_assessment_2
    sync_r1 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={'mock_score': 85},
    )
    assert sync_r1.status_code == 200
    adv_r1 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment', 'idempotency_key': 'adv-r1-stale'},
    )
    assert adv_r1.status_code == 201

    # Late webhook for Round 1 when candidate is now in coding_assessment_2 -> 409 without mutating
    webhook_client = app.test_client()
    stale_r1 = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={'provider_assessment_id': r1_assessment_id, 'score': 40},
        headers={'X-Playlogix-Secret': 'whsec-stale'},
    )
    assert stale_r1.status_code == 409

    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.current_stage == 'coding_assessment_2'
        assert stored.external_coding_result['score'] == 85
        assert stored.external_coding_results['coding_assessment']['score'] == 85
        assert 'coding_assessment_2' not in (stored.external_coding_results or {})

    # Invite Round 2, sync, and advance to ai_interview
    invite_r2 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'hard'},
    )
    assert invite_r2.status_code == 200
    r2_assessment_id = invite_r2.get_json()['playlogix_assessment']['provider_assessment_id']
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={'mock_score': 90},
    ).status_code == 200
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment_2', 'idempotency_key': 'adv-r2-stale'},
    ).status_code == 201

    # Late webhook after candidate moved to ai_interview -> 409 without mutating
    stale_ai = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={'provider_assessment_id': r2_assessment_id, 'score': 25},
        headers={'X-Playlogix-Secret': 'whsec-stale'},
    )
    assert stale_ai.status_code == 409

    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.current_stage == 'ai_interview'
        assert stored.status == 'coding_completed'
        assert stored.external_coding_result['score'] == 90
        assert stored.external_coding_results['coding_assessment_2']['score'] == 90
        stored.current_stage = 'coding_assessment_2'
        stored.status = 'rejected'
        get_application_service().save()

    # Webhook for rejected candidate -> 409 without mutating
    stale_rejected = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={'provider_assessment_id': r2_assessment_id, 'score': 100},
        headers={'X-Playlogix-Secret': 'whsec-stale'},
    )
    assert stale_rejected.status_code == 409
    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.status == 'rejected'
        assert stored.external_coding_result['score'] == 90


def test_playlogix_webhook_candidate_id_fallback_and_404():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(app, client, recommendation_threshold=70)

    webhook_client = app.test_client()
    # Unknown candidate_id -> 404
    missing = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={'candidate_id': 'nonexistent-app-id', 'score': 80},
    )
    assert missing.status_code == 404

    # Fallback by candidate_id when in coding_assessment
    ok = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={'candidate_id': application_id, 'score': 77},
    )
    assert ok.status_code == 200
    assert ok.get_json()['status'] == 'coding_completed'
    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.external_coding_result['score'] == 77
        assert stored.external_coding_results['coding_assessment']['score'] == 77


def test_manual_round1_score_does_not_bypass_coding_assessment_2():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')

    job_resp = client.post('/api/recruiter/jobs', json={
        'title': 'Backend Engineer',
        'description': 'Build reliable backend services.',
        'status': 'published',
        'public_slug': 'backend-manual-r1',
        'stage_order': ['online_assessment', 'coding_assessment', 'coding_assessment_2', 'ai_interview'],
        'coding_assessment_url': 'https://example.com/coding-r1',
        'recommendation_threshold': 75,
    })
    assert job_resp.status_code == 201
    job = job_resp.get_json()

    candidate_client = app.test_client()
    register_verified_user(candidate_client, 'Jane Candidate', 'jane@example.com', role='applicant')
    app_resp = candidate_client.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={
            'name': 'Jane Candidate',
            'email': 'jane@example.com',
            'cv': (BytesIO(b'%PDF-1.4\nBT\n(Resume) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf'),
        },
        content_type='multipart/form-data',
    )
    assert app_resp.status_code == 201
    application_id = app_resp.get_json()['id']

    with app.app_context():
        app_service = get_application_service()
        application = app_service.get_by_id(application_id)
        application.screening_result = {'score': 88, 'eligible': True, 'status': 'ok', 'criteria': [], 'summary': 'Strong match'}
        application.status = 'screening_eligible'
        app_service.save()

    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment', 'idempotency_key': 'adv-oa'},
    ).status_code == 201

    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/shortlist",
    ).status_code == 200

    manual_r1 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/coding-result",
        json={'score': 90, 'summary': 'Strong round 1'},
    )
    assert manual_r1.status_code == 200

    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.external_coding_results['coding_assessment']['score'] == 90

    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment', 'idempotency_key': 'adv-r1-manual'},
    ).status_code == 201

    blocked_r2 = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment_2', 'idempotency_key': 'adv-r2-blocked'},
    )
    assert blocked_r2.status_code == 409


def test_playlogix_webhook_non_ascii_secret_returns_401():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'PLAYLOGIX_MODE': 'mock',
        'PLAYLOGIX_WEBHOOK_SECRET': 'whsec-valid',
    })
    webhook_client = app.test_client()
    resp = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={'candidate_id': 'app-1', 'score': 85},
        headers={'X-Playlogix-Secret': 'secrèt-🔐'},
    )
    assert resp.status_code == 401


def test_reporting_service_includes_coding_assessment_2_results_and_actions():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(
        app,
        client,
        stage_order=['online_assessment', 'coding_assessment', 'coding_assessment_2', 'ai_interview'],
        recommendation_threshold=75,
    )

    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium'},
    ).status_code == 200
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={'mock_score': 80},
    ).status_code == 200
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment', 'idempotency_key': 'rep-adv-r1'},
    ).status_code == 201

    # Before Round 2 score: coding_assessment_2 is pending and advance action is not available
    dash_before = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert dash_before.status_code == 200
    cand_before = dash_before.get_json()['candidates'][0]
    r2_stage_before = next(s for s in cand_before['stage_results'] if s['stage_key'] == 'coding_assessment_2')
    assert r2_stage_before['state'] == 'pending'
    assert all(a['decision'] != 'advance' for a in cand_before['available_actions'])

    # Sync passing Round 2 score: coding_assessment_2 is completed and advance action is available
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'hard'},
    ).status_code == 200
    assert client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={'mock_score': 88},
    ).status_code == 200

    dash_after = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert dash_after.status_code == 200
    cand_after = dash_after.get_json()['candidates'][0]
    r2_stage_after = next(s for s in cand_after['stage_results'] if s['stage_key'] == 'coding_assessment_2')
    assert r2_stage_after['state'] == 'completed'
    assert r2_stage_after['score'] == 88
    assert {'decision': 'advance', 'expected_stage': 'coding_assessment_2'} in cand_after['available_actions']


def test_playlogix_assessment_passes_candidate_email_and_sync_handles_in_progress_and_cancelled(monkeypatch):
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
        'PLAYLOGIX_CALLBACK_URL': 'https://hiring.example/api/public/coding/playlogix/webhook',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(app, client)

    captured_kwargs = []
    original_create = PlaylogixClient.create_assessment

    def spy_create(self, **kwargs):
        captured_kwargs.append(kwargs)
        return original_create(self, **kwargs)

    monkeypatch.setattr(PlaylogixClient, 'create_assessment', spy_create)

    invite = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium', 'dsa_count': 2, 'aptitude': True},
    )
    assert invite.status_code == 200
    assert captured_kwargs[0]['candidate_email'] == 'jane@example.com'
    assert captured_kwargs[0]['callback_url'] == 'https://hiring.example/api/public/coding/playlogix/webhook'

    # In-progress result from Playlogix should return 200 without fabricating or overwriting score
    monkeypatch.setattr(
        PlaylogixClient,
        'fetch_results',
        lambda self, provider_assessment_id, mock_score=None: {
            'status': 'in_progress',
            'score': None,
            'summary': 'Playlogix assessment is in progress.',
            'details': {'integrity_violation_count': 1},
            'raw_format': 'json',
        },
    )
    in_prog = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={},
    )
    assert in_prog.status_code == 200
    in_prog_body = in_prog.get_json()
    assert in_prog_body['in_progress'] is True
    assert in_prog_body['status'] == 'in_progress'
    assert in_prog_body['playlogix_assessment']['status'] == 'invited'
    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.external_coding_result is None
        assert stored.status == 'shortlisted'

    # Cancelled result should mark assessment cancelled and coding_not_passed without fabricating score
    monkeypatch.setattr(
        PlaylogixClient,
        'fetch_results',
        lambda self, provider_assessment_id, mock_score=None: {
            'status': 'cancelled',
            'score': None,
            'summary': 'Playlogix assessment is cancelled.',
            'details': {'integrity_violation_count': 5},
            'raw_format': 'json',
        },
    )
    cancelled = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/sync",
        json={},
    )
    assert cancelled.status_code == 200
    cancelled_body = cancelled.get_json()
    assert cancelled_body['status'] == 'cancelled'
    assert cancelled_body['playlogix_assessment']['status'] == 'cancelled'
    with app.app_context():
        stored = get_application_service().get_by_id(application_id)
        assert stored.external_coding_result is None
        assert stored.status == 'coding_not_passed'


def test_playlogix_webhook_deduplicates_repeated_provider_assessment_id():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'EMAIL_TEST_MODE': True,
        'PLAYLOGIX_MODE': 'mock',
        'PLAYLOGIX_WEBHOOK_SECRET': 'whsec-dup',
    })
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'recruiter@example.com')
    job, application_id = _setup_job_and_application(app, client, recommendation_threshold=75)

    invite = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/playlogix/assessment",
        json={'difficulty_level': 'medium'},
    )
    assert invite.status_code == 200
    provider_assessment_id = invite.get_json()['playlogix_assessment']['provider_assessment_id']

    webhook_client = app.test_client()
    first = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={'provider_assessment_id': provider_assessment_id, 'candidate_id': application_id, 'score': 90},
        headers={'X-Playlogix-Secret': 'whsec-dup'},
    )
    assert first.status_code == 200
    first_recorded_at = first.get_json()['external_coding_result']['recorded_at']

    second = webhook_client.post(
        '/api/public/coding/playlogix/webhook',
        json={'provider_assessment_id': provider_assessment_id, 'candidate_id': application_id, 'score': 40},
        headers={'X-Playlogix-Secret': 'whsec-dup'},
    )
    assert second.status_code == 200
    second_body = second.get_json()
    assert second_body['duplicate'] is True
    assert second_body['external_coding_result']['score'] == 90
    assert second_body['external_coding_result']['recorded_at'] == first_recorded_at



