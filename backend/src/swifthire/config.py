import os
from pathlib import Path


class BaseConfig:
    SWIFTHYRE_ENV = os.environ.get('SWIFTHYRE_ENV', 'development').strip().lower() or 'development'
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-secret-key')
    DATABASE_URL = os.environ.get('DATABASE_URL', '')
    S3_ENDPOINT_URL = os.environ.get('S3_ENDPOINT_URL', '')
    S3_REGION = os.environ.get('S3_REGION', 'us-east-1') or 'us-east-1'
    S3_BUCKET = os.environ.get('S3_BUCKET', '')
    S3_ACCESS_KEY_ID = os.environ.get('S3_ACCESS_KEY_ID', '')
    S3_SECRET_ACCESS_KEY = os.environ.get('S3_SECRET_ACCESS_KEY', '')
    ONLINECOMPILER_API_KEY = os.environ.get('ONLINECOMPILER_API_KEY')
    BREVO_API_KEY = os.environ.get('BREVO_API_KEY')
    BREVO_FROM_EMAIL = os.environ.get('BREVO_FROM_EMAIL')
    SMTP_HOST = os.environ.get('SMTP_HOST', '')
    SMTP_PORT = int(os.environ.get('SMTP_PORT', '587') or '587')
    SMTP_USERNAME = os.environ.get('SMTP_USERNAME', '')
    SMTP_PASSWORD = os.environ.get('SMTP_PASSWORD', '')
    SMTP_FROM_EMAIL = os.environ.get('SMTP_FROM_EMAIL', '')
    SMTP_USE_TLS = os.environ.get('SMTP_USE_TLS', 'true').strip().lower() in {'1', 'true', 'yes', 'on'}
    SMTP_USE_SSL = os.environ.get('SMTP_USE_SSL', 'false').strip().lower() in {'1', 'true', 'yes', 'on'}
    EMAIL_TEST_MODE = os.environ.get('EMAIL_TEST_MODE', '').strip().lower() in {'1', 'true', 'yes', 'on'}
    FRONTEND_BASE_URL = os.environ.get('FRONTEND_BASE_URL', 'http://localhost:5173')
    _data_path = Path(os.environ.get('SWIFTHYRE_DATA_PATH', 'instance/swifthire.sqlite3'))
    SWIFTHYRE_DATA_PATH = str(_data_path if _data_path.is_absolute() else Path(__file__).resolve().parents[2] / _data_path)
    SWIFTHYRE_CV_UPLOAD_PATH = os.environ.get('SWIFTHYRE_CV_UPLOAD_PATH', '')
    SWIFTHYRE_DOCUMENT_UPLOAD_PATH = os.environ.get('SWIFTHYRE_DOCUMENT_UPLOAD_PATH', '')
    SWIFTHYRE_MODEL_ENDPOINT = os.environ.get('SWIFTHYRE_MODEL_ENDPOINT') or 'https://api.groq.com/openai/v1/chat/completions'
    SWIFTHYRE_MODEL_API_KEY = os.environ.get('GROQ_API_KEY', '')
    SWIFTHYRE_MODEL_NAME = os.environ.get('SWIFTHYRE_MODEL_NAME') or 'openai/gpt-oss-120b'
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
    GEMINI_LIVE_MODEL = os.environ.get('GEMINI_LIVE_MODEL', 'models/gemini-3.8-live')
    PLAYLOGIX_MODE = os.environ.get('PLAYLOGIX_MODE', 'mock').strip().lower() or 'mock'
    PLAYLOGIX_BASE_URL = os.environ.get('PLAYLOGIX_BASE_URL', '')
    PLAYLOGIX_API_KEY = os.environ.get('PLAYLOGIX_API_KEY', '')
    PLAYLOGIX_FORMAT = os.environ.get('PLAYLOGIX_FORMAT', 'json').strip().lower() or 'json'
    PLAYLOGIX_WEBHOOK_SECRET = os.environ.get('PLAYLOGIX_WEBHOOK_SECRET', '')
    PLAYLOGIX_CALLBACK_URL = os.environ.get('PLAYLOGIX_CALLBACK_URL', '')


def get_config():
    return BaseConfig
