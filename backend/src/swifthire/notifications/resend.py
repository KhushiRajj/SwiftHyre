from __future__ import annotations

import json
import math
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .base import EmailSender, SendResult


class ResendEmailSender(EmailSender):
    API_URL = 'https://api.resend.com/emails'

    def __init__(
        self,
        api_key: str | None,
        from_email: str | None,
        timeout_seconds: float = 10.0,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError('timeout_seconds must be finite and positive')
        self.api_key = api_key
        self.from_email = from_email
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
        if not self.api_key or not self.from_email:
            return SendResult(status='failed', error='email sender is not configured')
        if not to or not subject or not text or not idempotency_key:
            return SendResult(status='failed', error='invalid email payload')

        request = Request(
            self.API_URL,
            data=json.dumps({
                'from': self.from_email,
                'to': [to],
                'subject': subject,
                'text': text,
                **({'html': html} if html else {}),
            }).encode('utf-8'),
            headers={
                'Authorization': f'Bearer {self.api_key}',
                'Content-Type': 'application/json',
                'Idempotency-Key': idempotency_key,
            },
            method='POST',
        )

        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode('utf-8'))
        except HTTPError as error:
            try:
                error_body = json.loads(error.read().decode('utf-8'))
                detail = error_body.get('message') if isinstance(error_body, dict) else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                detail = None
            suffix = f': {detail}' if isinstance(detail, str) and detail else ''
            return SendResult(status='failed', error=f'email provider rejected request (HTTP {error.code}){suffix}')
        except TimeoutError:
            return SendResult(status='failed', error='email provider request timed out')
        except URLError:
            return SendResult(status='failed', error='email provider request failed')
        except (UnicodeDecodeError, json.JSONDecodeError):
            return SendResult(status='failed', error='email provider returned an invalid response')

        if not isinstance(body, dict) or not isinstance(body.get('id'), str) or not body['id']:
            return SendResult(status='failed', error='email provider returned no message ID')
        return SendResult(status='sent', message_id=body['id'])
