from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from secrets import token_urlsafe
from threading import RLock

from flask import current_app


@dataclass
class Interview:
    id: str
    token: str
    application_id: str
    job_id: str
    question: str
    status: str = 'pending'
    transcript: list[dict[str, str]] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    voice_consent_at: str | None = None

    def to_dict(self) -> dict:
        return {**vars(self), 'transcript': [dict(item) for item in self.transcript]}


class InterviewService:
    def __init__(self, state_store=None) -> None:
        self._state_store = state_store
        self._by_id: dict[str, Interview] = {}
        self._by_token: dict[str, Interview] = {}
        self._lock = RLock()
        for item in (state_store.load('interviews') if state_store else None) or []:
            interview = Interview(**item)
            self._by_id[interview.id] = interview
            self._by_token[interview.token] = interview

    def create(self, application_id: str, job_id: str, first_question: str) -> Interview:
        interview = Interview(
            id=f'interview-{token_urlsafe(9)}', token=token_urlsafe(32),
            application_id=application_id, job_id=job_id,
            question=first_question.strip(),
        )
        with self._lock:
            self._by_id[interview.id] = interview
            self._by_token[interview.token] = interview
            self.save()
        return interview

    def get_by_token(self, token: str) -> Interview | None:
        return self._by_token.get(token)

    def list_for_application(self, application_id: str) -> list[Interview]:
        return [item for item in self._by_id.values() if item.application_id == application_id]

    def delete_for_job(self, job_id: str) -> None:
        with self._lock:
            to_remove = [item for item in self._by_id.values() if item.job_id == job_id]
            if not to_remove:
                return
            for item in to_remove:
                self._by_id.pop(item.id, None)
                self._by_token.pop(item.token, None)
        self.save()

    def save(self) -> None:
        if self._state_store:
            with self._lock:
                self._state_store.save('interviews', [item.to_dict() for item in self._by_id.values()])


def get_interview_service() -> InterviewService:
    service = current_app.extensions.get('interview_service')
    if service is None:
        service = InterviewService(current_app.extensions.get('state_store'))
        current_app.extensions['interview_service'] = service
    return service
