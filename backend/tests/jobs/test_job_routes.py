from swifthire import create_app
from _auth_helpers import register_verified_user


def test_job_routes_and_public_job_view():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret-key'})
    client = app.test_client()

    register_verified_user(client, 'Alice Recruiter', 'alice@example.com')

    created = client.post('/api/recruiter/jobs', json={
        'title': 'Senior Product Designer',
        'description': 'Design product experiences.',
        'status': 'draft',
    })
    assert created.status_code == 201
    data = created.get_json()
    assert data['title'] == 'Senior Product Designer'
    assert data['description'] == 'Design product experiences.'
    assert data['status'] == 'draft'
    assert data['public_slug']

    listed = client.get('/api/recruiter/jobs')
    assert listed.status_code == 200
    assert len(listed.get_json()) == 1

    published = client.patch(f"/api/recruiter/jobs/{data['id']}", json={
        'status': 'published',
        'public_slug': data['public_slug'],
    })
    assert published.status_code == 200
    assert published.get_json()['status'] == 'published'

    public_view = client.get(f"/api/public/jobs/{data['public_slug']}")
    assert public_view.status_code == 200
    assert public_view.get_json()['title'] == 'Senior Product Designer'

    other_client = app.test_client()
    register_verified_user(other_client, 'Other Recruiter', 'other@example.com')
    owner_denied = other_client.get(f"/api/recruiter/jobs/{data['id']}")
    assert owner_denied.status_code == 403

    closed = client.patch(f"/api/recruiter/jobs/{data['id']}", json={'status': 'closed'})
    assert closed.status_code == 200
    hidden = client.get(f"/api/public/jobs/{data['public_slug']}")
    assert hidden.status_code == 404

    missing = client.get('/api/public/jobs/missing-slug')
    assert missing.status_code == 404
    assert data['recommendation_threshold'] == 60
