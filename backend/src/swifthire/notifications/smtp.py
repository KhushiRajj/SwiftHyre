from __future__ import annotations

from email.message import EmailMessage
from email.utils import make_msgid
import logging
import math
import smtplib
import ssl

from .base import EmailSender, SendResult

LOGGER = logging.getLogger(__name__)


class SmtpEmailSender(EmailSender):
    """Send real emails via SMTP (e.g., Gmail with STARTTLS/SSL and an App Password)."""

    def __init__(
        self,
        host: str | None,
        port: int = 587,
        username: str | None = None,
        password: str | None = None,
        from_email: str | None = None,
        use_tls: bool = True,
        use_ssl: bool = False,
        timeout_seconds: float = 15.0,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError('timeout_seconds must be finite and positive')
        self.host = (host or '').strip()
        self.port = int(port)
        self.username = (username or '').strip()
        self.password = password or ''
        self.from_email = (from_email or self.username).strip()
        self.use_tls = bool(use_tls)
        self.use_ssl = bool(use_ssl)
        self.timeout_seconds = timeout_seconds

    def send(
        self,
        to: str,
        subject: str,
        text: str,
        idempotency_key: str,
        *,
        html: str | None = None,
        inline_images: dict[str, bytes] | None = None,
    ) -> SendResult:
        if not self.host or not self.username or not self.password or not self.from_email:
            return SendResult(status='failed', error='SMTP email sender is not configured')
        if not to or not subject or not text:
            return SendResult(status='failed', error='invalid email payload')

        message_id = make_msgid()
        msg = EmailMessage()
        msg['From'] = self.from_email
        msg['To'] = to.strip()
        msg['Subject'] = subject
        msg['Message-ID'] = message_id
        msg.set_content(text)
        if html:
            msg.add_alternative(html, subtype='html')
            if inline_images:
                html_part = msg.get_payload()[1]
                for cid, image_bytes in inline_images.items():
                    if image_bytes:
                        html_part.add_related(
                            image_bytes,
                            maintype='image',
                            subtype='png',
                            cid=f'<{cid}>',
                            filename=f'{cid}.png',
                            disposition='inline',
                        )

        try:
            if self.use_ssl:
                context = ssl.create_default_context()
                with smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout_seconds, context=context) as server:
                    server.ehlo()
                    server.login(self.username, self.password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(self.host, self.port, timeout=self.timeout_seconds) as server:
                    server.ehlo()
                    if self.use_tls:
                        server.starttls(context=ssl.create_default_context())
                        server.ehlo()
                    server.login(self.username, self.password)
                    server.send_message(msg)
        except smtplib.SMTPAuthenticationError:
            LOGGER.warning('SMTP authentication failed for host=%s user=%s', self.host, self.username)
            return SendResult(status='failed', error='SMTP authentication failed (check username/app password)')
        except TimeoutError:
            LOGGER.warning('SMTP request timed out for host=%s', self.host)
            return SendResult(status='failed', error='SMTP request timed out')
        except (smtplib.SMTPException, OSError) as exc:
            LOGGER.warning('SMTP request failed for host=%s: %s', self.host, type(exc).__name__)
            return SendResult(status='failed', error='SMTP request failed')

        LOGGER.info('SMTP email sent via host=%s message_id=%s', self.host, message_id)
        return SendResult(status='sent', message_id=message_id)
