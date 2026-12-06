from io import BytesIO

from swifthire import create_app
from swifthire.applications.service import get_application_service
from swifthire.workflow.service import get_workflow_service
from _auth_helpers import register_verified_user


def test_recruiter_stage_decisions_are_scoped_and_idempotent():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key', 'DATABASE_URL': ''})
    client = app.test_client()

    register_verified_user(client, 'Recruiter A', 'a@example.com')

    job = client.post('/api/recruiter/jobs', json={
        'title': 'Senior Designer',
        'description': 'Design product experiences.',
        'status': 'published',
        'public_slug': 'senior-designer',
    })
    assert job.status_code == 201
    job_data = job.get_json()

    config = client.patch(f"/api/recruiter/jobs/{job_data['id']}", json={
        'stage_order': ['online_assessment', 'coding_assessment', 'voice_interview'],
        'recommendation_threshold': 80,
    })
    assert config.status_code == 200
    assert config.get_json()['stage_order'] == ['online_assessment', 'coding_assessment', 'voice_interview']
    assert config.get_json()['recommendation_threshold'] == 80

    candidate_client = app.test_client()
    register_verified_user(candidate_client, 'Jane Candidate', 'jane@example.com', role='applicant')
    application = candidate_client.post(
        f"/api/public/jobs/{job_data['public_slug']}/applications",
        data={
            'name': 'Jane Candidate',
            'email': 'jane@example.com',
            'cv': (BytesIO(b'%PDF-1.4\nBT\n(Resume) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf'),
        },
        content_type='multipart/form-data',
    )
    assert application.status_code == 201
    application_id = application.get_json()['id']

    # Simulate CV screening passed before advancing from online_assessment to coding_assessment
    with app.app_context():
        app_service = get_application_service()
        application = app_service.get_by_id(application_id)
        application.screening_result = {'score': 88, 'eligible': True, 'status': 'ok', 'criteria': [], 'summary': 'Strong match'}
        application.shortlist_email_status = 'sent'
        app_service.save()

    first = client.post(
        f"/api/recruiter/jobs/{job_data['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment', 'idempotency_key': 'decision-1'},
    )
    assert first.status_code == 201
    assert first.get_json()['decision'] == 'advance'
    with app.app_context():
        assert get_application_service().get_by_id(application_id).current_stage == 'coding_assessment'

    repeat = client.post(
        f"/api/recruiter/jobs/{job_data['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment', 'idempotency_key': 'decision-1'},
    )
    assert repeat.status_code == 200
    assert repeat.get_json()['id'] == first.get_json()['id']

    invalid = client.post(
        f"/api/recruiter/jobs/{job_data['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment', 'idempotency_key': 'decision-2'},
    )
    assert invalid.status_code == 409

    other_client = app.test_client()
    register_verified_user(other_client, 'Recruiter C', 'c@example.com')
    denied = other_client.post(
        f"/api/recruiter/jobs/{job_data['id']}/applications/{application_id}/decisions",
        json={'decision': 'reject', 'expected_stage': 'online_assessment', 'idempotency_key': 'decision-3'},
    )
    assert denied.status_code == 403

    threshold = client.post(
        f"/api/recruiter/jobs/{job_data['id']}/applications/{application_id}/decisions",
        json={'decision': 'advance', 'expected_stage': 'coding_assessment', 'idempotency_key': 'decision-4', 'recommendation_score': 70},
    )
    assert threshold.status_code == 201
    assert threshold.get_json()['decision'] == 'advance'
    assert threshold.get_json()['status'] == 'recommendation'


def test_list_decisions_for_application_returns_created_decisions_in_order():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key', 'DATABASE_URL': ''})
    client = app.test_client()
    register_verified_user(client, 'Recruiter', 'history@example.com')
    job = client.post('/api/recruiter/jobs', json={
        'title': 'Engineer',
        'description': 'Build reliable software.',
        'status': 'published',
        'public_slug': 'history-engineer',
    }).get_json()

    def apply(email: str):
        candidate_client = app.test_client()
        register_verified_user(candidate_client, 'Candidate', email, role='applicant')
        response = candidate_client.post(
            f"/api/public/jobs/{job['public_slug']}/applications",
            data={
                'name': 'Candidate',
                'email': email,
                'cv': (BytesIO(b'%PDF-1.4\n%%EOF'), 'resume.pdf', 'application/pdf'),
            },
            content_type='multipart/form-data',
        )
        assert response.status_code == 201
        return response.get_json()

    first_application = apply('first-history@example.com')
    second_application = apply('second-history@example.com')

    # Simulate CV screening passed before advancing from online_assessment
    with app.app_context():
        app_service = get_application_service()
        first_app = app_service.get_by_id(first_application['id'])
        first_app.screening_result = {'score': 88, 'eligible': True, 'status': 'ok', 'criteria': [], 'summary': 'Strong match'}
        app_service.save()

    first_decision = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{first_application['id']}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment'},
    ).get_json()
    second_decision = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{first_application['id']}/decisions",
        json={'decision': 'reject', 'expected_stage': 'coding_assessment'},
    ).get_json()
    client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{second_application['id']}/decisions",
        json={'decision': 'reject', 'expected_stage': 'online_assessment'},
    )

    with app.app_context():
        decisions = get_workflow_service().list_decisions_for_application(first_application['id'])

    assert [decision.id for decision in decisions] == [first_decision['id'], second_decision['id']]
    assert [decision.created_at for decision in decisions] == sorted(
        decision.created_at for decision in decisions
    )



def test_reject_sends_automatic_email_blocks_repeat_and_job_project_can_be_removed():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key', 'DATABASE_URL': '', 'EMAIL_TEST_MODE': True})
    client = app.test_client()
    register_verified_user(client, 'Recruiter Reject', 'reject-owner@example.com')

    job = client.post('/api/recruiter/jobs', json={
        'title': 'Platform Engineer',
        'description': 'Build resilient platform services.',
        'status': 'published',
        'public_slug': 'platform-engineer',
    }).get_json()

    candidate_client = app.test_client()
    register_verified_user(candidate_client, 'Sam Applicant', 'sam@example.com', role='applicant')
    app_resp = candidate_client.post(
        f"/api/public/jobs/{job['public_slug']}/applications",
        data={
            'name': 'Sam Applicant',
            'email': 'sam@example.com',
            'cv': (BytesIO(b'%PDF-1.4\n%%EOF'), 'resume.pdf', 'application/pdf'),
        },
        content_type='multipart/form-data',
    )
    assert app_resp.status_code == 201
    app_id = app_resp.get_json()['id']

    reject_resp = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{app_id}/decisions",
        json={'decision': 'reject', 'expected_stage': 'online_assessment', 'idempotency_key': 'rej-1'},
    )
    assert reject_resp.status_code == 201
    reject_data = reject_resp.get_json()
    assert reject_data['decision'] == 'reject'
    assert reject_data['application_status'] == 'rejected'
    assert reject_data['rejected_stage'] == 'online_assessment'
    assert reject_data['rejection_email_status'] == 'sent'

    with app.app_context():
        sent_messages = app.extensions['email_sender'].get_messages()
        assert any(
            msg['to'] == 'sam@example.com' and 'Platform Engineer' in msg['subject']
            for msg in sent_messages
        )
        updated = get_application_service().get_by_id(app_id)
        assert updated.status == 'rejected'
        assert updated.current_stage == 'rejected'
        assert updated.rejected_stage == 'online_assessment'
        assert updated.rejection_email_status == 'sent'

    detail_resp = client.get(f"/api/recruiter/jobs/{job['id']}/applications/{app_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.get_json()['rejection_email_status'] == 'sent'
    assert detail_resp.get_json()['rejected_stage'] == 'online_assessment'

    repeat_resp = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{app_id}/decisions",
        json={'decision': 'reject', 'expected_stage': 'online_assessment', 'idempotency_key': 'rej-2'},
    )
    assert repeat_resp.status_code == 409

    delete_resp = client.delete(f"/api/recruiter/jobs/{job['id']}")
    assert delete_resp.status_code == 200
    assert delete_resp.get_json()['deleted'] is True
    assert client.get('/api/recruiter/jobs').get_json() == []
    with app.app_context():
        assert get_application_service().list_for_job(job['id']) == []
