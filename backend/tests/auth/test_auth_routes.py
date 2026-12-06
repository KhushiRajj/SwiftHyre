from swifthire import create_app


def test_users_must_verify_email_before_role_scoped_sign_in():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret-key',
        'SWIFTHYRE_MODEL_ENDPOINT': '',
    })
    client = app.test_client()
    register = client.post('/api/auth/register', json={
        'name': 'Alex Applicant', 'email': 'ALEX@example.com',
        'password': 'secret123', 'role': 'applicant',
    })
    assert register.status_code == 201
    body = register.get_json()
    assert body['user']['role'] == 'applicant'
    assert body['verification_required'] is True
    assert body['user']['email_verified'] is False
    assert client.get('/api/auth/me').status_code == 401

    rejected_login = client.post('/api/auth/login', json={
        'email': 'alex@example.com', 'password': 'secret123',
    })
    assert rejected_login.status_code == 403
    assert rejected_login.get_json()['verification_required'] is True

    account = app.extensions['recruiter_service'].get_by_email('alex@example.com')
    verified = client.post('/api/auth/verify-email', json={'token': account.verification_token})
    assert verified.status_code == 200
    duplicate_token = client.post('/api/auth/verify-email', json={'token': account.verification_token or 'used'})
    assert duplicate_token.status_code == 400

    login = client.post('/api/auth/login', json={
        'email': 'alex@example.com', 'password': 'secret123',
    })
    assert login.status_code == 200
    assert login.get_json()['user']['role'] == 'applicant'
    assert client.get('/api/auth/me').get_json()['role'] == 'applicant'

    recruiter_only = client.get('/api/recruiter/jobs')
    assert recruiter_only.status_code == 401
    applicant_portal = client.get('/api/applicant/applications')
    assert applicant_portal.status_code == 200

    assert client.post('/api/auth/logout').get_json()['status'] == 'ok'
    assert client.get('/api/auth/me').status_code == 401


def test_email_is_unique_across_account_roles():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    client.post('/api/auth/register', json={
        'name': 'First User', 'email': 'same@example.com', 'password': 'secret123', 'role': 'recruiter',
    })
    duplicate = client.post('/api/auth/register', json={
        'name': 'Second User', 'email': 'same@example.com', 'password': 'secret123', 'role': 'applicant',
    })
    assert duplicate.status_code == 409


def test_login_enforces_optional_expected_role():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    client.post('/api/auth/register', json={
        'name': 'Recruiter One', 'email': 'rec@example.com', 'password': 'secret123', 'role': 'recruiter',
    })
    rec = app.extensions['recruiter_service'].get_by_email('rec@example.com')
    client.post('/api/auth/verify-email', json={'token': rec.verification_token})

    wrong_portal = client.post('/api/auth/login', json={
        'email': 'rec@example.com', 'password': 'secret123', 'expected_role': 'applicant',
    })
    assert wrong_portal.status_code == 403

    right_portal = client.post('/api/auth/login', json={
        'email': 'rec@example.com', 'password': 'secret123', 'expected_role': 'recruiter',
    })
    assert right_portal.status_code == 200



def test_recruiter_me_returns_company_name_from_profile_or_jobs():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()
    client.post('/api/auth/register', json={
        'name': 'Jane Recruiter',
        'company_name': 'Northstar Labs',
        'email': 'jane@northstar.example',
        'password': 'secret123',
        'role': 'recruiter',
    })
    rec = app.extensions['recruiter_service'].get_by_email('jane@northstar.example')
    client.post('/api/auth/verify-email', json={'token': rec.verification_token})
    client.post('/api/auth/login', json={'email': 'jane@northstar.example', 'password': 'secret123', 'expected_role': 'recruiter'})

    me_resp = client.get('/api/auth/me')
    assert me_resp.status_code == 200
    assert me_resp.get_json()['company_name'] == 'Northstar Labs'

    # When registered without company_name, /me falls back to job.company_name
    client2 = app.test_client()
    client2.post('/api/auth/register', json={
        'name': 'Fallback Recruiter',
        'email': 'fallback@example.com',
        'password': 'secret123',
        'role': 'recruiter',
    })
    rec2 = app.extensions['recruiter_service'].get_by_email('fallback@example.com')
    client2.post('/api/auth/verify-email', json={'token': rec2.verification_token})
    client2.post('/api/auth/login', json={'email': 'fallback@example.com', 'password': 'secret123', 'expected_role': 'recruiter'})
    client2.post('/api/recruiter/jobs', json={
        'title': 'Product Lead',
        'description': 'Lead product vision.',
        'company_name': 'Acme Robotics',
        'status': 'published',
    })

    me2 = client2.get('/api/auth/me')
    assert me2.status_code == 200
    assert me2.get_json()['company_name'] == 'Acme Robotics'
