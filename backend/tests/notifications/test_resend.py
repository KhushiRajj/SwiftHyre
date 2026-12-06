import json
from io import BytesIO
import math
from urllib.error import HTTPError, URLError
from unittest.mock import patch

import pytest

from swifthire import create_app
from swifthire.notifications.brevo import BrevoEmailSender
from swifthire.notifications.resend import ResendEmailSender


def test_send_posts_resend_payload_and_returns_message_id():
    response = BytesIO(b'{"id":"email_123"}')
    with patch('swifthire.notifications.resend.urlopen', return_value=response) as urlopen:
        result = ResendEmailSender('api-secret', 'SwiftHyre <hiring@example.com>').send(
            'candidate@example.com',
            'Your online assessment',
            'Open https://example.com/assessments/token',
            'assessment-token',
        )

    assert result.status == 'sent'
    assert result.message_id == 'email_123'
    request = urlopen.call_args.args[0]
    headers = {key.lower(): value for key, value in request.header_items()}
    assert request.full_url == 'https://api.resend.com/emails'
    assert json.loads(request.data) == {
        'from': 'SwiftHyre <hiring@example.com>',
        'to': ['candidate@example.com'],
        'subject': 'Your online assessment',
        'text': 'Open https://example.com/assessments/token',
    }
    assert headers['authorization'] == 'Bearer api-secret'
    assert headers['idempotency-key'] == 'assessment-token'
    assert urlopen.call_args.kwargs['timeout'] == 10.0


def test_missing_configuration_returns_failed():
    for sender in (ResendEmailSender(None, 'hiring@example.com'), ResendEmailSender('api-secret', None)):
        result = sender.send('candidate@example.com', 'Subject', 'Message', 'key')
        assert result.status == 'failed'
        assert result.message_id is None


def test_timeout_must_be_finite_and_positive():
    for timeout in (0, -1, math.inf, math.nan):
        with pytest.raises(ValueError):
            ResendEmailSender('api-secret', 'hiring@example.com', timeout_seconds=timeout)


def test_provider_error_returns_failed_without_leaking_credentials():
    error = HTTPError(
        'https://api.resend.com/emails',
        401,
        'unauthorized',
        hdrs=None,
        fp=BytesIO(b'api-secret'),
    )
    with patch('swifthire.notifications.resend.urlopen', side_effect=error):
        result = ResendEmailSender('api-secret', 'hiring@example.com').send(
            'candidate@example.com', 'Subject', 'Message', 'key'
        )

    assert result.status == 'failed'
    assert 'api-secret' not in str(result.to_dict())


def test_response_without_message_id_returns_failed():
    with patch('swifthire.notifications.resend.urlopen', return_value=BytesIO(b'{}')):
        result = ResendEmailSender('api-secret', 'hiring@example.com').send(
            'candidate@example.com', 'Subject', 'Message', 'key'
        )

    assert result.status == 'failed'
    assert result.message_id is None


def test_transport_error_returns_failed():
    with patch(
        'swifthire.notifications.resend.urlopen',
        side_effect=URLError('network unavailable'),
    ):
        result = ResendEmailSender('api-secret', 'hiring@example.com').send(
            'candidate@example.com', 'Subject', 'Message', 'key'
        )

    assert result.status == 'failed'


def test_transport_timeout_returns_failed():
    with patch(
        'swifthire.notifications.resend.urlopen',
        side_effect=TimeoutError('timed out'),
    ):
        result = ResendEmailSender('api-secret', 'hiring@example.com').send(
            'candidate@example.com', 'Subject', 'Message', 'key'
        )

    assert result.status == 'failed'


def test_app_configures_brevo_email_sender_from_settings():
    app = create_app({
        'TESTING': True,
        'BREVO_API_KEY': 'configured-key',
        'BREVO_FROM_EMAIL': 'SwiftHyre <verified@example.com>',
    })
    sender = app.extensions['email_sender']
    response = BytesIO(b'{"messageId":"email_configured"}')

    with patch('swifthire.notifications.brevo.urlopen', return_value=response) as urlopen:
        with app.app_context():
            result = sender.send('candidate@example.com', 'Subject', 'Message', 'key')

    request = urlopen.call_args.args[0]
    headers = {key.lower(): value for key, value in request.header_items()}
    assert isinstance(sender, BrevoEmailSender)
    assert app.config['FRONTEND_BASE_URL'] == 'http://localhost:5173'
    assert headers['api-key'] == 'configured-key'
    assert json.loads(request.data)['sender'] == {'name': 'SwiftHyre', 'email': 'verified@example.com'}
    assert result.message_id == 'email_configured'
