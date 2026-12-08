from __future__ import annotations

from hashlib import sha256
from time import monotonic
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request, session

from .service import get_recruiter_service
from ..notifications.branding import send_branded_email


auth_bp = Blueprint('auth', __name__, url_prefix='/api/auth')
PASSWORD_RESET_EMAIL_COOLDOWN_SECONDS = 5 * 60


@auth_bp.post('/register')
def register():
    service = get_recruiter_service()
    data = request.get_json(silent=True) or {}
    name_value = data.get('name')
    email_value = data.get('email')
    password_value = data.get('password')
    name = name_value.strip() if isinstance(name_value, str) else ''
    email = email_value.strip() if isinstance(email_value, str) else ''
    password = password_value if isinstance(password_value, str) else ''
    role = data.get('role', 'recruiter')
    company_value = data.get('company_name')
    company_name = company_value.strip() if isinstance(company_value, str) else ''

    if not name or not email or not password:
        return jsonify({'error': 'name, email and password are required'}), 400
    if '@' not in email or any(char.isspace() for char in email):
        return jsonify({'error': 'enter a valid email address'}), 400
    if len(password) < 8:
        return jsonify({'error': 'password must be at least 8 characters'}), 400
    if not isinstance(role, str) or role not in {'recruiter', 'applicant'}:
        return jsonify({'error': 'role must be recruiter or applicant'}), 400

    normalized_email = email.lower()
    if service.get_by_email(normalized_email) is not None:
        return jsonify({'error': 'email already registered'}), 409

    try:
        recruiter = service.create_recruiter(name, normalized_email, password, role, company_name=company_name)
    except ValueError:
        return jsonify({'error': 'email already registered'}), 409

    token = recruiter.verification_token
    session.clear()
    verify_url = f"{current_app.config['FRONTEND_BASE_URL'].rstrip('/')}/auth/verify?token={quote(token or '', safe='')}"
    email_result = send_branded_email(
        current_app.extensions['email_sender'], recruiter.email,
        'Verify your SwiftHyre email address',
        f'email-verification:{recruiter.id}:{recruiter.verification_expires_at}',
        recipient_name=recruiter.name, heading='Confirm your email address',
        paragraphs=[
            f'Thank you for creating a SwiftHyre {role} account. Confirm your email address to complete setup and access your account.',
            'If you did not create this account, you can ignore this message.',
        ],
        category='Account verification', action_label='Verify email address', action_url=verify_url,
    )
    response = jsonify({
        'user': recruiter.to_public_dict(),
        'verification_required': True,
        'email_status': email_result.status,
        'email_error': email_result.error,
        'email_test_mode': bool(current_app.config.get('EMAIL_TEST_MODE')),
    })
    response.status_code = 201
    return response


@auth_bp.post('/login')
def login():
    service = get_recruiter_service()
    data = request.get_json(silent=True) or {}
    email_value = data.get('email')
    password_value = data.get('password')
    email = email_value.strip().lower() if isinstance(email_value, str) else ''
    password = password_value if isinstance(password_value, str) else ''

    if not email or not password:
        return jsonify({'error': 'email and password are required'}), 400

    recruiter = service.authenticate(email, password)
    if recruiter is None:
        return jsonify({'error': 'invalid credentials'}), 401

    if not recruiter.email_verified:
        return jsonify({'error': 'Please verify your email before signing in.', 'verification_required': True}), 403

    session.clear()
    expected_role = data.get('expected_role')
    if isinstance(expected_role, str) and expected_role in {'recruiter', 'applicant'} and recruiter.role != expected_role:
        portal_name = 'Recruiter Portal' if recruiter.role == 'recruiter' else 'Candidate Portal'
        return jsonify({'error': f'This account is registered as a {recruiter.role}. Please sign in through the {portal_name}.'}), 403
    session['user_id'] = recruiter.id
    session['role'] = recruiter.role
    session['email_verified'] = True
    if recruiter.role == 'recruiter':
        session['recruiter_id'] = recruiter.id
    else:
        session['applicant_id'] = recruiter.id
    return jsonify({'user': recruiter.to_public_dict()})


@auth_bp.post('/verify-email')
def verify_email():
    data = request.get_json(silent=True) or {}
    token = data.get('token')
    if not isinstance(token, str) or not token:
        return jsonify({'error': 'verification token is required'}), 400
    user = get_recruiter_service().verify_email(token)
    if user is None:
        return jsonify({'error': 'verification link is invalid or expired'}), 400
    session.clear()
    return jsonify({'status': 'verified', 'user': user.to_public_dict()})


@auth_bp.post('/resend-verification')
def resend_verification():
    data = request.get_json(silent=True) or {}
    email = data.get('email', '')
    if not isinstance(email, str) or not email.strip():
        return jsonify({'error': 'email is required'}), 400
    user = get_recruiter_service().get_by_email(email)
    if user is None or user.email_verified:
        return jsonify({'status': 'ok'})
    token = get_recruiter_service().issue_verification_token(user)
    verify_url = f"{current_app.config['FRONTEND_BASE_URL'].rstrip('/')}/auth/verify?token={quote(token, safe='')}"
    result = send_branded_email(
        current_app.extensions['email_sender'], user.email,
        'Verify your SwiftHyre email address',
        f'email-verification:{user.id}:{user.verification_expires_at}',
        recipient_name=user.name, heading='Confirm your email address',
        paragraphs=['Use the secure button below to verify your email address and continue to your SwiftHyre account.',
                    'If you did not request this email, you can safely ignore it.'],
        category='Account verification', action_label='Verify email address', action_url=verify_url,
    )
    return jsonify({'status': result.status, 'error': result.error, 'email_test_mode': bool(current_app.config.get('EMAIL_TEST_MODE'))})


@auth_bp.post('/request-password-reset')
def request_password_reset():
    data = request.get_json(silent=True) or {}
    email = data.get('email', '')
    if not isinstance(email, str) or not email.strip():
        return jsonify({'error': 'email is required'}), 400
    cooldowns = current_app.extensions['password_reset_email_cooldowns']
    cooldown_lock = current_app.extensions['password_reset_email_cooldown_lock']
    cooldown_key = sha256(email.strip().lower().encode('utf-8')).hexdigest()
    now = monotonic()
    with cooldown_lock:
        last_requested = cooldowns.get(cooldown_key)
        if last_requested is not None and now - last_requested < PASSWORD_RESET_EMAIL_COOLDOWN_SECONDS:
            # Keep the response indistinguishable for existing and unknown accounts.
            return jsonify({'status': 'ok', 'email_test_mode': bool(current_app.config.get('EMAIL_TEST_MODE'))})
        cooldowns[cooldown_key] = now
        if len(cooldowns) > 10_000:
            for key, requested_at in list(cooldowns.items()):
                if now - requested_at >= PASSWORD_RESET_EMAIL_COOLDOWN_SECONDS:
                    cooldowns.pop(key, None)
            if len(cooldowns) > 10_000:
                oldest_key = min(cooldowns, key=cooldowns.get)
                cooldowns.pop(oldest_key, None)
    service = get_recruiter_service()
    user = service.get_by_email(email)
    # Keep the response generic to avoid disclosing which emails have accounts.
    if user is not None:
        token = service.issue_password_reset_token(user)
        reset_url = f"{current_app.config['FRONTEND_BASE_URL'].rstrip('/')}/auth/reset-password?token={quote(token, safe='')}&role={quote(user.role, safe='')}"
        result = send_branded_email(
            current_app.extensions['email_sender'], user.email,
            'Reset your SwiftHyre password',
            f'password-reset:{user.id}:{user.password_reset_expires_at}',
            recipient_name=user.name, heading='Reset your password',
            paragraphs=[
                'We received a request to reset the password for your SwiftHyre account. Use the secure link below to choose a new password.',
                'For your security, this link expires in one hour. If you did not request a password reset, no action is needed and your password will remain unchanged.',
            ],
            category='Account security', action_label='Reset password', action_url=reset_url,
            details=[('Link validity', '1 hour')],
        )
        if result.status != 'sent':
            current_app.logger.warning('Password reset email failed for account=%s: %s', user.id, result.error)
            with cooldown_lock:
                if cooldowns.get(cooldown_key) == now:
                    cooldowns.pop(cooldown_key, None)
    return jsonify({'status': 'ok', 'email_test_mode': bool(current_app.config.get('EMAIL_TEST_MODE'))})


@auth_bp.post('/reset-password')
def reset_password():
    data = request.get_json(silent=True) or {}
    token = data.get('token')
    password = data.get('password')
    if not isinstance(token, str) or not token:
        return jsonify({'error': 'password reset token is required'}), 400
    if not isinstance(password, str) or len(password) < 8:
        return jsonify({'error': 'password must be at least 8 characters'}), 400
    if not get_recruiter_service().reset_password(token, password):
        return jsonify({'error': 'password reset link is invalid or expired'}), 400
    session.clear()
    return jsonify({'status': 'password_reset'})


@auth_bp.post('/logout')
def logout():
    session.clear()
    return jsonify({'status': 'ok'})


@auth_bp.get('/me')
def me():
    service = get_recruiter_service()
    user_id = session.get('user_id') or session.get('recruiter_id')
    if not user_id:
        return jsonify({'error': 'authentication required'}), 401

    recruiter = service.get_by_id(user_id)
    if recruiter is None:
        session.clear()
        return jsonify({'error': 'authentication required'}), 401

    payload = recruiter.to_public_dict()
    if recruiter.role == 'recruiter' and not str(payload.get('company_name') or '').strip():
        from ..jobs.service import get_job_service
        jobs = get_job_service().list_for_recruiter(recruiter.id)
        latest_company = next((job.company_name.strip() for job in reversed(jobs) if getattr(job, 'company_name', '').strip()), '')
        payload['company_name'] = latest_company or recruiter.name
    return jsonify(payload)
