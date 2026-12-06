def register_verified_user(client, name: str, email: str, password: str = 'secret123', role: str = 'recruiter'):
    registered = client.post('/api/auth/register', json={
        'name': name, 'email': email, 'password': password, 'role': role,
    })
    assert registered.status_code == 201
    service = client.application.extensions['recruiter_service']
    account = service.get_by_email(email)
    assert account is not None and account.verification_token
    verified = client.post('/api/auth/verify-email', json={'token': account.verification_token})
    assert verified.status_code == 200
    logged_in = client.post('/api/auth/login', json={'email': email, 'password': password})
    assert logged_in.status_code == 200
    sender = client.application.extensions.get('email_sender')
    if hasattr(sender, 'messages'):
        sender.messages.clear()
    return registered.get_json()['user']
