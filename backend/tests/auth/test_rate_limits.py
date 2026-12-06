from swifthire import create_app


def test_auth_login_rate_limit_returns_retry_after_and_security_headers():
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret-key',
        'SWIFTHYRE_DATA_PATH': ':memory:',
    })
    client = app.test_client()

    for _ in range(10):
        response = client.post('/api/auth/login', json={'email': 'unknown@example.com', 'password': 'wrong'})
        assert response.status_code == 401

    limited = client.post('/api/auth/login', json={'email': 'unknown@example.com', 'password': 'wrong'})
    assert limited.status_code == 429
    assert int(limited.headers['Retry-After']) > 0
    assert limited.headers['Cache-Control'] == 'no-store'
    assert limited.headers['X-Content-Type-Options'] == 'nosniff'
    assert limited.headers['X-Frame-Options'] == 'DENY'
