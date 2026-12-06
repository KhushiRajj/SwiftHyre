from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier

import pytest

from swifthire import create_app
from swifthire.applications.service import get_application_service
from swifthire.assessments.service import AssessmentService, get_assessment_service
from swifthire.notifications.base import SendResult
from _auth_helpers import register_verified_user


def _register_recruiter(client, email='recruiter@example.com'):
    return register_verified_user(client, 'Recruiter One', email)


def _publish_job(client, job_name='Senior Designer', slug='senior-designer'):
    response = client.post('/api/recruiter/jobs', json={
        'title': job_name,
        'description': 'Design product experiences.',
        'status': 'published',
        'public_slug': slug,
    })
    assert response.status_code == 201
    return response.get_json()


def _apply(client, slug='senior-designer', name='Jane Candidate', email='jane@example.com'):
    candidate = client.application.test_client()
    register_verified_user(candidate, name, email, role='applicant')
    return candidate.post(
        f'/api/public/jobs/{slug}/applications',
        data={
            'name': name,
            'email': email,
            'cv': (BytesIO(b'%PDF-1.4\nBT\n(Resume) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf'),
        },
        content_type='multipart/form-data',
    )


class FakeEmailSender:
    def __init__(self, status='sent', error=None):
        self.status = status
        self.error = error
        self.messages = []

    def send(self, to, subject, text, idempotency_key):
        self.messages.append({
            'to': to,
            'subject': subject,
            'text': text,
            'idempotency_key': idempotency_key,
        })
        return SendResult(
            status=self.status,
            message_id='resend-message-id' if self.status == 'sent' else None,
            error=self.error,
        )


def test_email_invitation_and_quiz_flow_are_reviewed_and_scoped():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    sender = FakeEmailSender()
    app.extensions['email_sender'] = sender
    client = app.test_client()

    _register_recruiter(client)
    job = _publish_job(client)
    application = _apply(client, slug=job['public_slug'])
    assert application.status_code == 201
    application_id = application.get_json()['id']

    invite = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/invite",
        json={'stage': 'online_assessment'},
    )
    assert invite.status_code == 201
    invite_payload = invite.get_json()
    assert invite_payload['stage'] == 'online_assessment'
    assert 'token' not in invite_payload
    assert invite_payload['status'] == 'sent'
    candidate_token = sender.messages[0]['idempotency_key']
    assert sender.messages[0]['to'] == 'jane@example.com'
    assert sender.messages[0]['subject'] == 'Your online assessment for Senior Designer'
    assert f'http://localhost:5173/assessments/{candidate_token}' in sender.messages[0]['text']

    candidate_client = app.test_client()
    assessment = candidate_client.get(f'/api/assessments/{candidate_token}')
    assert assessment.status_code == 200
    assert assessment.get_json()['questions']
    assert len(assessment.get_json()['questions']) == 10
    assert all('answer' not in question for question in assessment.get_json()['questions'])
    with app.app_context():
        stored_assessment = get_assessment_service().get_by_token(candidate_token)
        correct_answers = {
            question.id: question.answer
            for question in stored_assessment.questions
        }

    submission = candidate_client.post(
        f'/api/assessments/{candidate_token}/submit',
        json={'answers': correct_answers},
    )
    assert submission.status_code == 200
    assert submission.get_json()['status'] == 'submitted'
    assert submission.get_json()['score'] == 100

    repeat = candidate_client.get(f'/api/assessments/{candidate_token}')
    assert repeat.status_code == 200
    assert repeat.get_json() == {'status': 'submitted'}
    assert candidate_client.post(
        f'/api/assessments/{candidate_token}/submit',
        json={'answers': {'q1': 'A'}},
    ).status_code == 404

    missing = candidate_client.get('/api/assessments/not-a-real-token')
    assert missing.status_code == 404


def test_provider_failures_leave_retryable_status_and_review_gate():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    sender = FakeEmailSender(status='failed', error='Resend request timed out.')
    app.extensions['email_sender'] = sender
    client = app.test_client()

    _register_recruiter(client, email='recruiter-two@example.com')
    job = _publish_job(client, job_name='Growth Lead', slug='growth-lead')
    application = _apply(client, slug=job['public_slug'], email='candidate-two@example.com')
    assert application.status_code == 201
    application_id = application.get_json()['id']

    invite = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/invite",
        json={'stage': 'online_assessment'},
    )
    assert invite.status_code == 201
    assert invite.get_json()['status'] == 'failed'
    assert 'token' not in invite.get_json()
    assert invite.get_json()['error'] == 'Resend request timed out.'
    failed_token = sender.messages[0]['idempotency_key']
    assert f'/assessments/{failed_token}' in sender.messages[0]['text']

    candidate_client = app.test_client()
    assessment = candidate_client.get(f'/api/assessments/{failed_token}')
    assert assessment.status_code == 404

    review = client.get(f"/api/recruiter/jobs/{job['id']}/applications/{application_id}/assessments")
    assert review.status_code == 200
    body = review.get_json()
    assert len(body) >= 1
    assert body[0]['status'] in {'not_sent', 'pending_review'}
    assert all('token' not in item for item in body)


def test_invitation_rejects_non_online_stages_without_sending_email():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    sender = FakeEmailSender()
    app.extensions['email_sender'] = sender
    client = app.test_client()
    _register_recruiter(client)
    job = _publish_job(client)
    application = _apply(client, slug=job['public_slug']).get_json()

    response = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/invite",
        json={'stage': 'coding_assessment'},
    )

    assert response.status_code == 409
    assert sender.messages == []


def test_invitation_rejects_applications_outside_online_stage():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    sender = FakeEmailSender()
    app.extensions['email_sender'] = sender
    client = app.test_client()
    _register_recruiter(client)
    job = _publish_job(client)
    application = _apply(client, slug=job['public_slug']).get_json()
    with app.app_context():
        get_application_service().get_by_id(application['id']).current_stage = 'coding_assessment'

    response = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/invite",
        json={'stage': 'online_assessment'},
    )

    assert response.status_code == 409
    assert sender.messages == []


def test_duplicate_active_invitation_is_rejected_without_sending_email():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    sender = FakeEmailSender()
    app.extensions['email_sender'] = sender
    client = app.test_client()
    _register_recruiter(client)
    job = _publish_job(client)
    application = _apply(client, slug=job['public_slug']).get_json()
    invite_url = f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/invite"

    first = client.post(invite_url, json={'stage': 'online_assessment'})
    duplicate = client.post(invite_url, json={'stage': 'online_assessment'})

    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert 'token' not in first.get_json()
    first_token = sender.messages[0]['idempotency_key']
    with app.app_context():
        stored_assessment = get_assessment_service().get_by_token(first_token)
        correct_answers = {
            question.id: question.answer
            for question in stored_assessment.questions
        }
    submitted = client.post(
        f'/api/assessments/{first_token}/submit',
        json={'answers': correct_answers},
    )
    after_submission = client.post(invite_url, json={'stage': 'online_assessment'})

    assert submitted.status_code == 200
    assert after_submission.status_code == 409
    assert len(sender.messages) == 1


def test_retry_revokes_the_prior_failed_invitation_token():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    sender = FakeEmailSender(status='failed')
    app.extensions['email_sender'] = sender
    client = app.test_client()
    _register_recruiter(client)
    job = _publish_job(client)
    application = _apply(client, slug=job['public_slug']).get_json()
    invite_url = f"/api/recruiter/jobs/{job['id']}/applications/{application['id']}/invite"

    failed = client.post(invite_url, json={'stage': 'online_assessment'})
    assert 'token' not in failed.get_json()
    old_token = sender.messages[0]['idempotency_key']
    sender.status = 'sent'
    retried = client.post(invite_url, json={'stage': 'online_assessment'})
    assert 'token' not in retried.get_json()
    new_token = sender.messages[1]['idempotency_key']

    assert failed.get_json()['status'] == 'failed'
    assert retried.get_json()['status'] == 'sent'
    assert new_token != old_token
    assert client.get(f'/api/assessments/{old_token}').status_code == 404
    assert client.get(f'/api/assessments/{new_token}').status_code == 200
    assert len(sender.messages) == 2


def test_concurrent_invitation_creation_allows_only_one_active_assessment():
    service = AssessmentService()
    start = Barrier(2)

    def create_invitation():
        start.wait()
        try:
            return service.create_invitation('application', 'job', 'online_assessment')
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: create_invitation(), range(2)))

    assert sum(result is not None for result in results) == 1
    assert len(service.get_application_assessments('application')) == 1


@pytest.mark.parametrize('invalid_answers', [
    {},
    {'q1': 'A'},
    {'q1': 'A', 'unknown': 'B'},
    ['A'],
])
def test_invalid_answer_maps_do_not_consume_tokens_or_score(invalid_answers):
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    with app.app_context():
        assessment = get_assessment_service().create_assessment('application', 'job', 'online_assessment')
        assessment.status = 'pending_review'

    response = app.test_client().post(
        f'/api/assessments/{assessment.token}/submit',
        json={'answers': invalid_answers},
    )

    assert response.status_code == 400
    assert assessment.used_token is False
    assert assessment.answers == {}
    assert assessment.score is None


def test_invalid_choices_do_not_consume_tokens_or_score():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    with app.app_context():
        assessment = get_assessment_service().create_assessment('application', 'job', 'online_assessment')
        assessment.status = 'pending_review'
        answers = {question.id: question.choices[0] for question in assessment.questions}
        answers[assessment.questions[0].id] = 'not-a-choice'

    response = app.test_client().post(
        f'/api/assessments/{assessment.token}/submit',
        json={'answers': answers},
    )

    assert response.status_code == 400
    assert assessment.used_token is False
    assert assessment.answers == {}
    assert assessment.score is None


def test_extra_answers_do_not_consume_tokens_or_score():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    with app.app_context():
        assessment = get_assessment_service().create_assessment('application', 'job', 'online_assessment')
        assessment.status = 'pending_review'
        answers = {question.id: question.choices[0] for question in assessment.questions}
        answers['extra'] = 'A'

    response = app.test_client().post(
        f'/api/assessments/{assessment.token}/submit',
        json={'answers': answers},
    )

    assert response.status_code == 400
    assert assessment.used_token is False
    assert assessment.status == 'pending_review'
    assert assessment.answers == {}
    assert assessment.score is None
