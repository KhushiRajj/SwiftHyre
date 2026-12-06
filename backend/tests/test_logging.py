import io
import logging
import smtplib
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import pytest

from swifthire import create_app
from swifthire.ai.cloud_provider import CloudModelProvider
from swifthire.notifications.smtp import SmtpEmailSender


def _cleanup_swifthire_log_handlers():
    logger = logging.getLogger('swifthire')
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


def test_create_app_configures_rotating_log_file_and_avoids_duplicates(tmp_path):
    _cleanup_swifthire_log_handlers()
    try:
        db_path = tmp_path / 'swifthire.sqlite3'
        app1 = create_app({
            'TESTING': False,
            'SECRET_KEY': 'log-test-secret',
            'SWIFTHYRE_DATA_PATH': str(db_path),
            'EMAIL_TEST_MODE': True,
        })
        app2 = create_app({
            'TESTING': False,
            'SECRET_KEY': 'log-test-secret',
            'SWIFTHYRE_DATA_PATH': str(db_path),
            'EMAIL_TEST_MODE': True,
        })
        log_file = tmp_path / 'logs' / 'swifthire.log'
        assert log_file.exists()

        logger = logging.getLogger('swifthire')
        file_handlers = [h for h in logger.handlers if getattr(h, 'baseFilename', '').endswith('swifthire.log')]
        assert len(file_handlers) == 1

        logging.getLogger('swifthire.test_probe').warning('probe warning message')
        for handler in logger.handlers:
            handler.flush()
        assert 'probe warning message' in log_file.read_text(encoding='utf-8')
    finally:
        for app in (locals().get('app1'), locals().get('app2')):
            if app is not None:
                app.extensions['screening_queue'].close()
                app.extensions['state_store'].close()
        _cleanup_swifthire_log_handlers()


def test_cloud_provider_and_smtp_log_failures_without_leaking_secrets(caplog):
    caplog.set_level(logging.WARNING, logger='swifthire')

    provider = CloudModelProvider(
        endpoint='https://api.groq.com/openai/v1/chat/completions',
        api_key='super-secret-groq-key',
        model='openai/gpt-oss-120b',
    )
    err = HTTPError(
        'https://api.groq.com/openai/v1/chat/completions',
        403,
        'Forbidden',
        {},
        io.BytesIO(b'{"detail":"Error 1010 blocked"}'),
    )
    with patch('swifthire.ai.cloud_provider.urlopen', side_effect=err):
        with pytest.raises(RuntimeError):
            provider.complete(job_description='Python', resume_text='Python')

    assert '403' in caplog.text
    assert 'Error 1010 blocked' in caplog.text
    assert 'super-secret-groq-key' not in caplog.text

    caplog.clear()
    server = MagicMock()
    server.login.side_effect = smtplib.SMTPAuthenticationError(535, b'Bad credentials super-secret-pass')
    smtp_cls = MagicMock()
    smtp_cls.return_value.__enter__.return_value = server
    with patch('swifthire.notifications.smtp.smtplib.SMTP', smtp_cls):
        SmtpEmailSender('smtp.gmail.com', 587, 'user@gmail.com', 'super-secret-pass').send(
            'cand@example.com', 'Subj', 'Body', 'k1'
        )
    assert 'SMTP authentication failed' in caplog.text
    assert 'super-secret-pass' not in caplog.text
