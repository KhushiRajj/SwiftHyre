import math
import smtplib
from unittest.mock import ANY, MagicMock, patch

import pytest

from swifthire import create_app
from swifthire.notifications.smtp import SmtpEmailSender


def test_smtp_missing_configuration_returns_failed():
    for sender in (
        SmtpEmailSender(None, 587, 'user@gmail.com', 'secret'),
        SmtpEmailSender('smtp.gmail.com', 587, None, 'secret'),
        SmtpEmailSender('smtp.gmail.com', 587, 'user@gmail.com', None),
    ):
        result = sender.send('candidate@example.com', 'Subject', 'Body', 'key-1')
        assert result.status == 'failed'
        assert result.message_id is None


def test_smtp_timeout_must_be_finite_and_positive():
    for timeout in (0, -1, math.inf, math.nan):
        with pytest.raises(ValueError):
            SmtpEmailSender('smtp.gmail.com', 587, 'user@gmail.com', 'secret', timeout_seconds=timeout)


def test_smtp_starttls_sends_email_and_returns_message_id():
    server = MagicMock()
    smtp_cls = MagicMock()
    smtp_cls.return_value.__enter__.return_value = server

    with patch('swifthire.notifications.smtp.smtplib.SMTP', smtp_cls):
        result = SmtpEmailSender(
            host='smtp.gmail.com',
            port=587,
            username='recruiter@gmail.com',
            password='app-password',
            from_email='SwiftHyre <recruiter@gmail.com>',
            use_tls=True,
        ).send('candidate@example.com', 'Coding invite', 'Open https://example.com', 'key-1')

    assert result.status == 'sent'
    assert result.message_id is not None
    smtp_cls.assert_called_once_with('smtp.gmail.com', 587, timeout=15.0)
    server.ehlo.assert_called()
    server.starttls.assert_called_once()
    server.login.assert_called_once_with('recruiter@gmail.com', 'app-password')
    server.send_message.assert_called_once()
    msg = server.send_message.call_args.args[0]
    assert msg['From'] == 'SwiftHyre <recruiter@gmail.com>'
    assert msg['To'] == 'candidate@example.com'
    assert msg['Subject'] == 'Coding invite'
    assert 'Open https://example.com' in msg.get_content()


def test_smtp_ssl_uses_smtp_ssl():
    server = MagicMock()
    smtp_ssl_cls = MagicMock()
    smtp_ssl_cls.return_value.__enter__.return_value = server

    with patch('swifthire.notifications.smtp.smtplib.SMTP_SSL', smtp_ssl_cls):
        result = SmtpEmailSender(
            host='smtp.gmail.com',
            port=465,
            username='recruiter@gmail.com',
            password='app-password',
            use_tls=False,
            use_ssl=True,
        ).send('candidate@example.com', 'Hello', 'Body text', 'key-2')

    assert result.status == 'sent'
    smtp_ssl_cls.assert_called_once_with('smtp.gmail.com', 465, timeout=15.0, context=ANY)
    server.starttls.assert_not_called()
    server.login.assert_called_once_with('recruiter@gmail.com', 'app-password')


def test_smtp_auth_and_transport_errors_return_failed_without_leaking_password():
    server = MagicMock()
    server.login.side_effect = smtplib.SMTPAuthenticationError(535, b'Bad credentials app-password')
    smtp_cls = MagicMock()
    smtp_cls.return_value.__enter__.return_value = server

    with patch('swifthire.notifications.smtp.smtplib.SMTP', smtp_cls):
        result = SmtpEmailSender('smtp.gmail.com', 587, 'user@gmail.com', 'app-password').send(
            'candidate@example.com', 'Subject', 'Body', 'key-3'
        )

    assert result.status == 'failed'
    assert 'app-password' not in (result.error or '')

    with patch('swifthire.notifications.smtp.smtplib.SMTP', side_effect=TimeoutError('timed out')):
        timeout_res = SmtpEmailSender('smtp.gmail.com', 587, 'user@gmail.com', 'app-password').send(
            'candidate@example.com', 'Subject', 'Body', 'key-4'
        )
    assert timeout_res.status == 'failed'


def test_app_configures_smtp_email_sender_when_smtp_host_set():
    app = create_app({
        'TESTING': True,
        'EMAIL_TEST_MODE': False,
        'SMTP_HOST': 'smtp.gmail.com',
        'SMTP_PORT': 587,
        'SMTP_USERNAME': 'recruiter@gmail.com',
        'SMTP_PASSWORD': 'my-app-password',
        'SMTP_USE_TLS': True,
    })
    sender = app.extensions['email_sender']
    assert isinstance(sender, SmtpEmailSender)
    assert sender.from_email == 'recruiter@gmail.com'



def test_smtp_attaches_html_and_inline_swifthire_logo():
    from swifthire.notifications.branding import build_coding_assessment_email

    subject, text, html_body, inline_images = build_coding_assessment_email(
        candidate_name='Ada Lovelace',
        job_title='Platform Engineer',
        company_name='Northstar Labs',
        round_number=2,
        assessment_link='https://play-logix.vercel.app/assessment/plx-2',
        difficulty_level='medium',
        dsa_count=2,
        aptitude=True,
    )
    assert 'Coding assessment 2' in subject
    assert 'Coding Assessment 2' in text
    assert 'Coding Assessment 2' in html_body
    assert 'cid:swifthire-logo' in html_body
    assert inline_images['swifthire-logo'].startswith(b'\x89PNG')

    server = MagicMock()
    smtp_cls = MagicMock()
    smtp_cls.return_value.__enter__.return_value = server
    with patch('swifthire.notifications.smtp.smtplib.SMTP', smtp_cls):
        result = SmtpEmailSender('smtp.gmail.com', 587, 'recruiter@gmail.com', 'app-password').send(
            'ada@example.com',
            subject,
            text,
            'key-logo-1',
            html=html_body,
            inline_images=inline_images,
        )
    assert result.status == 'sent'
    sent_msg = server.send_message.call_args[0][0]
    raw_mime = sent_msg.as_string()
    assert 'Content-ID: <swifthire-logo>' in raw_mime
    assert 'image/png' in raw_mime
    assert 'Coding Assessment 2' in raw_mime
