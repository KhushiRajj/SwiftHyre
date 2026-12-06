from __future__ import annotations

from threading import Lock

from .base import EmailSender, SendResult


class DevelopmentEmailSender(EmailSender):
    """Capture outbound messages for local testing without contacting an ESP."""

    def __init__(self) -> None:
        self._messages: list[dict[str, str]] = []
        self._lock = Lock()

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
        with self._lock:
            message_id = f'dev-email-{len(self._messages) + 1}'
            entry = {
                'id': message_id,
                'to': to,
                'subject': subject,
                'text': text,
            }
            if html:
                entry['html'] = html
            self._messages.append(entry)
        return SendResult(status='sent', message_id=message_id)

    def get_messages(self) -> list[dict[str, str]]:
        with self._lock:
            return [message.copy() for message in self._messages]
