from flask import Flask, jsonify, request
from pathlib import Path
from collections import defaultdict, deque
from threading import Lock
from time import monotonic
from werkzeug.middleware.proxy_fix import ProxyFix

from .applications.recruiter_routes import recruiter_applications_bp
from .applications.routes import applications_bp
from .applications.service import ApplicationService
from .assessments.routes import assessments_bp
from .auth.routes import auth_bp
from .auth.service import RecruiterService
from .coding.routes import coding_bp
from .coding.runner import CodeRunner
from .coding.service import CodingChallengeService
from .config import get_config
from .jobs.routes import jobs_bp
from .logging_config import configure_logging
from .jobs.service import JobService
from .interviews.routes import interviews_bp
from .interviews.service import InterviewService
from .hr_rounds.routes import hr_rounds_bp
from .notifications.brevo import BrevoEmailSender
from .notifications.development import DevelopmentEmailSender
from .notifications.routes import dev_mail_bp
from .notifications.smtp import SmtpEmailSender
from .persistence import StateConflict, StateStore
from .postgres_persistence import PostgresScreeningQueue, PostgresStateStore
from .reporting.routes import reporting_bp
from .workflow.routes import workflow_bp
from .screening.queue import ScreeningQueue
from .voice.routes import voice_bp


def clear_cached_services(app: Flask) -> None:
    """Drop cached *_service instances so the next access reloads from shared state."""
    for key in [name for name in app.extensions if name.endswith('_service')]:
        app.extensions.pop(key, None)


def create_app(config_overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(get_config())
    if config_overrides:
        app.config.update(config_overrides)

    auth_limits = {
        'auth.login': (10, 15 * 60),
        'auth.register': (5, 60 * 60),
        'auth.resend_verification': (5, 15 * 60),
        'auth.request_password_reset': (5, 15 * 60),
        'auth.reset_password': (10, 15 * 60),
    }
    auth_attempts = defaultdict(deque)
    auth_attempts_lock = Lock()
    app.extensions['auth_rate_limit_attempts'] = auth_attempts

    @app.before_request
    def limit_auth_requests():
        limit = auth_limits.get(request.endpoint or '')
        if limit is None:
            return None
        maximum, window_seconds = limit
        now = monotonic()
        key = (request.remote_addr or 'unknown', request.endpoint)
        with auth_attempts_lock:
            attempts = auth_attempts[key]
            while attempts and now - attempts[0] >= window_seconds:
                attempts.popleft()
            if len(attempts) >= maximum:
                retry_after = max(1, int(window_seconds - (now - attempts[0])))
                response = jsonify({'error': 'Too many attempts. Please try again later.'})
                response.status_code = 429
                response.headers['Retry-After'] = str(retry_after)
                return response
            attempts.append(now)
            if len(auth_attempts) > 10_000:
                while len(auth_attempts) > 9_000:
                    auth_attempts.pop(next(iter(auth_attempts)))
        return None

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        if request.path.startswith('/api/auth/'):
            response.headers.setdefault('Cache-Control', 'no-store')
        if env == 'production':
            response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
        return response

    env = str(app.config.get('SWIFTHYRE_ENV') or 'development').strip().lower()
    if env == 'production' and not app.config.get('TESTING'):
        secret_key = app.config.get('SECRET_KEY')
        if not secret_key or not str(secret_key).strip() or str(secret_key).strip() in {'dev-secret-key', 'change-me'}:
            raise RuntimeError('SECRET_KEY must be set to a non-default value in production.')
        app.config['SESSION_COOKIE_SECURE'] = True
        app.config['SESSION_COOKIE_HTTPONLY'] = True
        app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.config.setdefault('SESSION_COOKIE_HTTPONLY', True)
    app.config.setdefault('SESSION_COOKIE_SAMESITE', 'Lax')

    state_path = app.config.get('SWIFTHYRE_DATA_PATH')
    if app.config.get('TESTING') and not (config_overrides and 'SWIFTHYRE_DATA_PATH' in config_overrides):
        state_path = ':memory:'
    if state_path == ':memory:':
        private_upload_root = Path(app.instance_path) / 'private_uploads'
    else:
        private_upload_root = Path(state_path).expanduser().resolve().parent / 'private_uploads'
    if not app.config.get('SWIFTHYRE_CV_UPLOAD_PATH'):
        app.config['SWIFTHYRE_CV_UPLOAD_PATH'] = str(private_upload_root / 'cv')
    if not app.config.get('SWIFTHYRE_DOCUMENT_UPLOAD_PATH'):
        app.config['SWIFTHYRE_DOCUMENT_UPLOAD_PATH'] = str(private_upload_root / 'documents')
    if not app.config.get('TESTING'):
        configure_logging(private_upload_root.parent / 'logs')
    database_url = (app.config.get('DATABASE_URL') or '').strip()
    if database_url:
        app.extensions['state_store'] = PostgresStateStore(database_url)
        app.extensions['screening_queue'] = PostgresScreeningQueue(database_url)

        @app.teardown_appcontext
        def _clear_postgres_service_caches(_exc=None) -> None:
            clear_cached_services(app)
    else:
        app.extensions['state_store'] = StateStore(state_path or ':memory:')
        state_store = app.extensions['state_store']
        app.extensions['screening_queue'] = ScreeningQueue(state_path or ':memory:', state_store.connection, state_store.lock)

    with app.app_context():
        app.extensions['recruiter_service'] = RecruiterService(app.extensions['state_store'])
        app.extensions['job_service'] = JobService(app.extensions['state_store'])
        app.extensions['application_service'] = ApplicationService(state_store=app.extensions['state_store'])
        app.extensions['job_service'].ensure_cv_screening_stage(app.extensions['application_service'])
        app.extensions['interview_service'] = InterviewService(app.extensions['state_store'])
        app.extensions['coding_service'] = CodingChallengeService(
            runner=CodeRunner(api_key=app.config.get('ONLINECOMPILER_API_KEY')),
            state_store=app.extensions['state_store'],
        )
    if app.config.get('EMAIL_TEST_MODE'):
        app.extensions['email_sender'] = DevelopmentEmailSender()
    elif (app.config.get('SMTP_HOST') or '').strip():
        app.extensions['email_sender'] = SmtpEmailSender(
            host=app.config.get('SMTP_HOST'),
            port=app.config.get('SMTP_PORT', 587),
            username=app.config.get('SMTP_USERNAME'),
            password=app.config.get('SMTP_PASSWORD'),
            from_email=app.config.get('SMTP_FROM_EMAIL') or app.config.get('SMTP_USERNAME'),
            use_tls=app.config.get('SMTP_USE_TLS', True),
            use_ssl=app.config.get('SMTP_USE_SSL', False),
        )
    else:
        app.extensions['email_sender'] = BrevoEmailSender(
            api_key=app.config.get('BREVO_API_KEY'),
            from_email=app.config.get('BREVO_FROM_EMAIL'),
        )

    app.register_blueprint(auth_bp)
    app.register_blueprint(jobs_bp)
    app.register_blueprint(applications_bp)
    app.register_blueprint(recruiter_applications_bp)
    app.register_blueprint(workflow_bp)
    app.register_blueprint(assessments_bp)
    app.register_blueprint(reporting_bp)
    app.register_blueprint(coding_bp)
    app.register_blueprint(interviews_bp)
    app.register_blueprint(hr_rounds_bp)
    app.register_blueprint(voice_bp)
    app.register_blueprint(dev_mail_bp)

    @app.get('/api/health')
    def health():
        return jsonify({'status': 'ok'})

    @app.errorhandler(StateConflict)
    def state_conflict(error):
        service_for_namespace = {
            'recruiters': 'recruiter_service', 'jobs': 'job_service',
            'applications': 'application_service', 'decisions': 'workflow_service',
            'assessments': 'assessment_service', 'interviews': 'interview_service',
            'coding': 'coding_service', 'applicant_documents': 'applicant_document_service',
        }
        for namespace in error.affected_namespaces:
            service_name = service_for_namespace.get(namespace)
            if service_name:
                app.extensions.pop(service_name, None)
        return jsonify({'error': str(error)}), 409

    return app
