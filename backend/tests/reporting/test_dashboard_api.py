from io import BytesIO

from swifthire.assessments.service import get_assessment_service
from swifthire import create_app
from swifthire.applications.service import get_application_service
from swifthire.assessments.service import get_assessment_service
from swifthire.coding.runner import ExecutionResult
from swifthire.coding.service import CodingChallengeService
from swifthire.jobs.service import get_job_service
from swifthire.workflow.service import get_workflow_service
from _auth_helpers import register_verified_user


class FakeRunner:
    def __init__(self, results):
        self.results = list(results)

    def run(self, source, language, stdin, timeout_seconds):
        return self.results.pop(0)


def _register_recruiter(client, email: str):
    return register_verified_user(client, 'Recruiter', email)


def _create_job(client, title='Senior Designer', slug='senior-designer'):
    response = client.post('/api/recruiter/jobs', json={
        'title': title,
        'description': 'Design product experiences.',
        'status': 'published',
        'public_slug': slug,
    })
    assert response.status_code == 201
    return response.get_json()


def _apply(client, slug: str, email: str):
    candidate = client.application.test_client()
    register_verified_user(candidate, 'Jane Candidate', email, role='applicant')
    response = candidate.post(
        f'/api/public/jobs/{slug}/applications',
        data={
            'name': 'Jane Candidate',
            'email': email,
            'cv': (BytesIO(b'%PDF-1.4\nBT\n(Resume) Tj\nET\n%%EOF'), 'resume.pdf', 'application/pdf'),
        },
        content_type='multipart/form-data',
    )
    assert response.status_code == 201
    return response.get_json()


def test_dashboard_requires_recruiter_auth():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    recruiter = _register_recruiter(client, 'owner@example.com')
    job = _create_job(client)

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200

    other_client = app.test_client()
    response = other_client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 401


def test_dashboard_is_scoped_to_job_owner():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    owner_client = app.test_client()
    other_client = app.test_client()

    _register_recruiter(owner_client, 'owner-a@example.com')
    _register_recruiter(other_client, 'owner-b@example.com')

    owner_job = _create_job(owner_client, title='Product Designer', slug='product-designer')
    other_job = _create_job(other_client, title='Data Analyst', slug='data-analyst')

    _apply(owner_client, owner_job['public_slug'], 'candidate-one@example.com')
    _apply(other_client, other_job['public_slug'], 'candidate-two@example.com')

    dashboard = owner_client.get(f"/api/recruiter/jobs/{owner_job['id']}/dashboard")
    assert dashboard.status_code == 200
    payload = dashboard.get_json()
    assert payload['job']['id'] == owner_job['id']
    assert payload['counts']['total'] == 1
    assert len(payload['candidates']) == 1
    assert payload['candidates'][0]['status'] in {'pending', 'recommended', 'rejected', 'advanced'}


def test_dashboard_counts_only_returned_candidates():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    _register_recruiter(client, 'count-owner@example.com')
    job = _create_job(client, title='UX Researcher', slug='ux-researcher')

    for index in range(3):
        app_id = _apply(client, job['public_slug'], f'candidate-{index}@example.com')['id']

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload['counts']['total'] == len(payload['candidates']) == 3
    assert payload['counts']['active'] == 3
    assert payload['counts']['rejected'] == 0
    assert sum(payload['counts']['by_status'].values()) == payload['counts']['total']
    reject_res = client.post(
        f"/api/recruiter/jobs/{job['id']}/applications/{app_id}/decisions",
        json={'decision': 'reject', 'expected_stage': 'online_assessment'},
    )
    assert reject_res.status_code == 201
    after_reject = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard").get_json()
    assert after_reject['counts']['total'] == 3
    assert after_reject['counts']['active'] == 2
    assert after_reject['counts']['rejected'] == 1


def test_stage_result_states_do_not_invent_scores():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    _register_recruiter(client, 'stage-owner@example.com')
    job = _create_job(client, title='Marketing Lead', slug='marketing-lead')
    application = _apply(client, job['public_slug'], 'marketer@example.com')

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    payload = response.get_json()
    candidate = payload['candidates'][0]
    assert candidate['match_result']['score'] is None
    assert candidate['stage_results'][0]['score'] is None
    assert candidate['match_result']['state'] in {'pending', 'failed', 'unavailable'}


def test_dashboard_omits_private_artifacts():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    _register_recruiter(client, 'private-owner@example.com')
    job = _create_job(client, title='Engineer', slug='engineer')
    _apply(client, job['public_slug'], 'engineer-candidate@example.com')

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    payload = response.get_json()
    serialized = str(payload)
    assert 'resume.pdf' not in serialized
    assert 'object_key' not in serialized
    assert 'provider' not in serialized.lower()
    assert 'transcript' not in serialized.lower()
    assert 'audio' not in serialized.lower()


def test_decision_action_delegates_to_phase3_service():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    _register_recruiter(client, 'decision-owner@example.com')
    job = _create_job(client, title='Operations Manager', slug='operations-manager')
    application = _apply(client, job['public_slug'], 'ops@example.com')

    # Simulate CV screening passed before advancing from online_assessment to coding_assessment
    with app.app_context():
        app_service = get_application_service()
        app_obj = app_service.get_by_id(application['id'])
        app_obj.screening_result = {'score': 88, 'eligible': True, 'status': 'ok', 'criteria': [], 'summary': 'Strong match'}
        app_service.save()

    response = client.post(
        f"/api/recruiter/applications/{application['id']}/decisions",
        json={'decision': 'advance', 'expected_stage': 'online_assessment'},
    )
    assert response.status_code == 201
    payload = response.get_json()
    assert payload['decision'] == 'advance'
    assert payload['expected_stage'] == 'online_assessment'


def test_missing_and_failed_results_have_no_score():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    recruiter = _register_recruiter(client, 'missing-result-owner@example.com')
    job = _create_job(client, title='Engineer', slug='missing-result-engineer')
    application = _apply(client, job['public_slug'], 'missing@example.com')

    with app.app_context():
        service = CodingChallengeService(runner=FakeRunner([
            ExecutionResult('timeout', '', 'Timed out.', 10),
        ]))
        app.extensions['coding_service'] = service
        challenge = service.create_challenge(
            job['id'],
            recruiter['id'],
            'Private challenge',
            'Solve the problem.',
            ['python'],
            private_test_cases=[{'input': '', 'expected_output': 'secret'}],
        )
        service.create_submission(challenge.id, application['id'], 'python', 'private source')

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    candidate = response.get_json()['candidates'][0]
    stages = {result['stage_key']: result for result in candidate['stage_results']}
    assert stages['online_assessment']['state'] == 'pending'
    assert stages['online_assessment']['score'] is None
    assert stages['coding_assessment']['state'] == 'unavailable'
    assert stages['coding_assessment']['score'] is None
    assert 'voice_interview' not in stages


def test_completed_assessment_and_coding_results_are_aggregated():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    recruiter = _register_recruiter(client, 'completed-result-owner@example.com')
    job = _create_job(client, title='Engineer', slug='completed-result-engineer')
    first_application = _apply(client, job['public_slug'], 'first@example.com')
    second_application = _apply(client, job['public_slug'], 'second@example.com')

    with app.app_context():
        assessment = get_assessment_service().create_assessment(
            first_application['id'],
            job['id'],
            'online_assessment',
        )
        assessment.status = 'submitted'
        assessment.score = 82

        service = CodingChallengeService(runner=FakeRunner([
            ExecutionResult('completed', 'one', '', 1, 0),
            ExecutionResult('completed', 'two', '', 1, 0),
            ExecutionResult('completed', 'one', '', 1, 0),
            ExecutionResult('completed', 'wrong', '', 1, 0),
        ]))
        app.extensions['coding_service'] = service
        challenge = service.create_challenge(
            job['id'],
            recruiter['id'],
            'Private challenge',
            'Solve the problem.',
            ['python'],
            private_test_cases=[
                {'input': 'first', 'expected_output': 'one'},
                {'input': 'second', 'expected_output': 'two'},
            ],
        )
        service.create_submission(challenge.id, first_application['id'], 'python', 'private source')
        service.create_submission(challenge.id, second_application['id'], 'python', 'another private source')

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    payload = response.get_json()
    candidates = {candidate['application_id']: candidate for candidate in payload['candidates']}
    first_stages = {result['stage_key']: result for result in candidates[first_application['id']]['stage_results']}
    second_stages = {result['stage_key']: result for result in candidates[second_application['id']]['stage_results']}
    assert first_stages['online_assessment']['state'] == 'completed'
    assert first_stages['online_assessment']['score'] == 82
    assert first_stages['coding_assessment']['state'] == 'completed'
    assert first_stages['coding_assessment']['score'] == 100
    assert second_stages['coding_assessment']['state'] == 'completed'
    assert second_stages['coding_assessment']['score'] == 50
    serialized = str(payload)
    assert 'private source' not in serialized
    assert 'another private source' not in serialized
    assert 'secret' not in serialized


def test_decisions_are_listed_without_private_workflow_access():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    recruiter = _register_recruiter(client, 'decision-history-owner@example.com')
    job = _create_job(client, title='Engineer', slug='decision-history-engineer')
    application = _apply(client, job['public_slug'], 'decision-history@example.com')

    with app.app_context():
        app_service = get_application_service()
        app_obj = app_service.get_by_id(application['id'])
        app_obj.screening_result = {'score': 88, 'eligible': True, 'status': 'ok', 'criteria': [], 'summary': 'Strong match'}
        app_service.save()

        get_workflow_service().decide(
            job_id=job['id'],
            application_id=application['id'],
            recruiter_id=recruiter['id'],
            decision='advance',
            expected_stage='online_assessment',
        )

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    candidate = response.get_json()['candidates'][0]
    assert candidate['decision_history'][0]['decision'] == 'advance'
    assert candidate['decision_history'][0]['expected_stage'] == 'online_assessment'


def test_available_actions_follow_application_stage_and_status():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    _register_recruiter(client, 'actions-owner@example.com')
    job = _create_job(client, title='Engineer', slug='actions-engineer')
    application = _apply(client, job['public_slug'], 'actions@example.com')

    with app.app_context():
        record = get_application_service().get_by_id(application['id'])
        record.current_stage = 'not-configured'

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    assert response.get_json()['candidates'][0]['available_actions'] == []

    with app.app_context():
        record.current_stage = 'online_assessment'
        record.status = 'rejected'

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    assert response.get_json()['candidates'][0]['available_actions'] == []

    with app.app_context():
        record.status = 'pending'
        # Set up screening to make advance action available
        record.screening_result = {'score': 88, 'eligible': True, 'status': 'ok', 'criteria': [], 'summary': 'Strong match'}

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    actions = response.get_json()['candidates'][0]['available_actions']
    assert actions == [
        {'decision': 'advance', 'expected_stage': 'online_assessment'},
        {'decision': 'reject', 'expected_stage': 'online_assessment'},
    ]


def test_final_stage_does_not_offer_noop_advance():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    _register_recruiter(client, 'final-stage-owner@example.com')
    job = _create_job(client, title='Engineer', slug='final-stage-engineer')
    application = _apply(client, job['public_slug'], 'final-stage@example.com')

    with app.app_context():
        get_job_service().get_by_id(job['id']).stage_order = ['voice_interview']
        get_application_service().get_by_id(application['id']).current_stage = 'voice_interview'

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    actions = response.get_json()['candidates'][0]['available_actions']
    assert actions == [{'decision': 'reject', 'expected_stage': 'voice_interview'}]


def test_dashboard_projects_latest_assessment_invitation_without_private_data():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    _register_recruiter(client, 'assessment-states-owner@example.com')
    job = _create_job(client, title='Engineer', slug='assessment-states-engineer')
    applications = [
        _apply(client, job['public_slug'], f'candidate-{index}@example.com')
        for index in range(5)
    ]

    with app.app_context():
        service = get_assessment_service()

        accepted = service.create_assessment(applications[1]['id'], job['id'], 'online_assessment')
        accepted.status = 'pending_review'

        failed = service.create_assessment(applications[2]['id'], job['id'], 'online_assessment')
        failed.status = 'not_sent'
        failed.delivery_error = 'Resend request timed out.'

        old_attempt = service.create_assessment(applications[3]['id'], job['id'], 'online_assessment')
        old_attempt.status = 'revoked'
        latest_attempt = service.create_assessment(applications[3]['id'], job['id'], 'online_assessment')
        latest_attempt.status = 'pending_review'

        submitted = service.create_assessment(applications[4]['id'], job['id'], 'online_assessment')
        submitted.status = 'submitted'
        submitted.score = 87
        submitted.answers = {'q1': 'private-answer-marker'}
        submitted.questions[0].answer = 'private-key-marker'

    response = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert response.status_code == 200
    candidates = {
        candidate['application_id']: candidate
        for candidate in response.get_json()['candidates']
    }

    assert candidates[applications[0]['id']]['assessment_invitation'] == {'state': 'not_invited'}
    assert candidates[applications[1]['id']]['assessment_invitation'] == {'state': 'accepted'}
    assert candidates[applications[2]['id']]['assessment_invitation'] == {
        'state': 'failed',
        'error': 'Resend request timed out.',
    }
    assert candidates[applications[3]['id']]['assessment_invitation'] == {'state': 'accepted'}
    submitted_candidate = candidates[applications[4]['id']]
    assert submitted_candidate['assessment_invitation'] == {'state': 'submitted'}
    stages = {result['stage_key']: result for result in submitted_candidate['stage_results']}
    assert stages['online_assessment']['score'] == 87

    serialized = str(response.get_json())
    assert all(
        assessment.token not in serialized
        for assessment in (accepted, failed, old_attempt, latest_attempt, submitted)
    )
    assert 'private-answer-marker' not in serialized
    assert 'private-key-marker' not in serialized



def test_dashboard_heals_rejected_stage_with_stale_status():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    _register_recruiter(client, 'heal-owner@example.com')
    job = _create_job(client, title='Data Engineer', slug='data-engineer')
    app_a = _apply(client, job['public_slug'], 'active-de@example.com')
    app_b = _apply(client, job['public_slug'], 'stale-rejected@example.com')

    with app.app_context():
        service = get_application_service()
        rec = service.get_by_id(app_b['id'])
        rec.status = 'screening_eligible'
        rec.current_stage = 'rejected'
        rec.rejected_stage = 'coding_assessment'
        service.save()

    dashboard = client.get(f"/api/recruiter/jobs/{job['id']}/dashboard")
    assert dashboard.status_code == 200
    payload = dashboard.get_json()
    assert payload['counts']['total'] == 2
    assert payload['counts']['active'] == 1
    assert payload['counts']['rejected'] == 1
    by_id = {c['application_id']: c for c in payload['candidates']}
    assert by_id[app_a['id']]['status'] != 'rejected'
    assert by_id[app_b['id']]['status'] == 'rejected'
