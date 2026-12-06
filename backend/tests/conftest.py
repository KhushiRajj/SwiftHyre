import os
from pathlib import Path
import sys

for _env_key in (
    'DATABASE_URL',
    'PLAYLOGIX_MODE',
    'PLAYLOGIX_BASE_URL',
    'PLAYLOGIX_API_KEY',
    'PLAYLOGIX_FORMAT',
    'PLAYLOGIX_WEBHOOK_SECRET',
    'PLAYLOGIX_CALLBACK_URL',
    'SMTP_HOST',
    'SMTP_PORT',
    'SMTP_USERNAME',
    'SMTP_PASSWORD',
    'SMTP_FROM_EMAIL',
    'SMTP_USE_TLS',
    'SMTP_USE_SSL',
    'EMAIL_TEST_MODE',
):
    os.environ.pop(_env_key, None)

TESTS_DIRECTORY = str(Path(__file__).resolve().parent)
if TESTS_DIRECTORY not in sys.path:
    sys.path.insert(0, TESTS_DIRECTORY)
