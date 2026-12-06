from io import BytesIO

from swifthire import create_app
from _auth_helpers import register_verified_user


def test_recruiter_jobs_applications_and_cvs_survive_app_restart(tmp_path):
    database_path = str(tmp_path / 'swifthire.sqlite3')
    config = {
        'TESTING': True,
        'SECRET_KEY': 'persistent-test-secret',
        'SWIFTHYRE_DATA_PATH': database_path,
    }
    first_app = create_app(config)
    first_client = first_app.test_client()
    register_verified_user(first_client, 'Recruiter', 'recruiter@example.com')
    created_job = first_client.post('/api/recruiter/jobs', json={
        'title': 'Designer',
        'description': 'Lead design strategy',
        'status': 'published',
        'public_slug': 'designer',
    }).get_json()
    candidate = first_app.test_client()
    register_verified_user(candidate, 'Candidate', 'candidate@example.com', role='applicant')
    candidate.post(
        '/api/public/jobs/designer/applications',
        data={
            'name': 'Candidate',
            'email': 'candidate@example.com',
            'cv': (BytesIO(b'%PDF-1.4\nBT\n(Lead design strategy) Tj\nET\n%%EOF'), 'cv.pdf', 'application/pdf'),
        },
        content_type='multipart/form-data',
    )
    first_app.extensions['state_store'].close()

    restarted_app = create_app(config)
    client = restarted_app.test_client()
    login = client.post('/api/auth/login', json={
        'email': 'recruiter@example.com', 'password': 'secret123',
    })
    assert login.status_code == 200
    jobs = client.get('/api/recruiter/jobs').get_json()
    assert [job['id'] for job in jobs] == [created_job['id']]

    applications = client.get(f"/api/recruiter/jobs/{created_job['id']}/applications").get_json()
    assert len(applications) == 1
    application = applications[0]
    assert application['applicant_name'] == 'Candidate'

    cv = client.get(
        f"/api/recruiter/jobs/{created_job['id']}/applications/{application['id']}/cv"
    )
    assert cv.status_code == 200
    assert cv.mimetype == 'application/pdf'
    assert b'Lead design strategy' in cv.data
