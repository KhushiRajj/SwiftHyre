from __future__ import annotations

import json
import math
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .base import EmailSender, SendResult


class BrevoEmailSender(EmailSender):
    API_URL = 'https://api.brevo.com/v3/smtp/email'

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
            return SendResult(status='failed', error='Brevo email sender is not configured')
        if not to or not subject or not text:
            return SendResult(status='failed', error='invalid email payload')

        sender_name = 'SwiftHyre'
        sender_address = self.from_email.strip()
        match = re.fullmatch(r'\s*(.*?)\s*<([^<>]+)>\s*', sender_address)
        if match:
            sender_name = match.group(1).strip().strip('"') or sender_name
            sender_address = match.group(2).strip()

        request = Request(
            self.API_URL,
            data=json.dumps({
                'sender': {'name': sender_name, 'email': sender_address},
                'to': [{'email': to}],
                'subject': subject,
                'textContent': text,
                **({'htmlContent': html} if html else {}),
            }).encode('utf-8'),
            headers={
                'api-key': self.api_key,
                'accept': 'application/json',
                'Content-Type': 'application/json',
                'User-Agent': 'SwiftHyre/1.0',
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
            return SendResult(status='failed', error=f'Brevo rejected email (HTTP {error.code}){suffix}')
        except TimeoutError:
            return SendResult(status='failed', error='Brevo request timed out')
        except URLError:
            return SendResult(status='failed', error='Brevo request failed')
        except (UnicodeDecodeError, json.JSONDecodeError):
            return SendResult(status='failed', error='Brevo returned an invalid response')

        if not isinstance(body, dict) or not isinstance(body.get('messageId'), str) or not body['messageId']:
            return SendResult(status='failed', error='Brevo returned no message ID')
        return SendResult(status='sent', message_id=body['messageId'])
