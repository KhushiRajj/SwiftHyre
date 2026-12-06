from __future__ import annotations

from typing import Dict
from hashlib import sha256
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from werkzeug.security import generate_password_hash

from flask import current_app

from .models import Recruiter


class RecruiterService:
    def __init__(self, state_store=None) -> None:
        self._state_store = state_store
        self._users_by_email: Dict[str, Recruiter] = {}
        self._users_by_id: Dict[str, Recruiter] = {}
        for item in (state_store.load('recruiters') if state_store else None) or []:
            legacy_token = item.pop('verification_token', None)
            if legacy_token and not item.get('verification_token_digest'):
                item['verification_token_digest'] = self._digest(legacy_token)
            item['verification_token'] = None
            recruiter = Recruiter(**item)
            self._users_by_email[recruiter.email] = recruiter
            self._users_by_id[recruiter.id] = recruiter

    def create_recruiter(self, name: str, email: str, password: str, role: str = 'recruiter', company_name: str = '') -> Recruiter:
        normalized_email = email.strip().lower()
        if normalized_email in self._users_by_email:
            raise ValueError('email already registered')

        if role not in {'recruiter', 'applicant'}:
            raise ValueError('role must be recruiter or applicant')
        recruiter = Recruiter.create(name=name, email=normalized_email, password=password, role=role, company_name=company_name)
        if recruiter.verification_token:
            recruiter.verification_token_digest = self._digest(recruiter.verification_token)
        self._users_by_email[normalized_email] = recruiter
        self._users_by_id[recruiter.id] = recruiter
        self._save()
        return recruiter

    def _save(self) -> None:
        if self._state_store:
            self._state_store.save('recruiters', [
                {key: value for key, value in vars(user).items() if key != 'verification_token'}
                for user in self._users_by_id.values()
            ])

    @staticmethod
    def _digest(token: str) -> str:
        return sha256(token.encode('utf-8')).hexdigest()

    def authenticate(self, email: str, password: str) -> Recruiter | None:
        recruiter = self._users_by_email.get(email.strip().lower())
        if recruiter is None or not recruiter.verify_password(password):
            return None
        return recruiter

    def get_by_email(self, email: str) -> Recruiter | None:
        return self._users_by_email.get(email.strip().lower())

    def verify_email(self, token: str) -> Recruiter | None:
        for user in self._users_by_id.values():
            if user.verification_token_digest and user.verification_token_digest == self._digest(token):
                try:
                    expires = datetime.fromisoformat(user.verification_expires_at or '')
                except ValueError:
                    return None
                if expires.tzinfo is None:
                    expires = expires.replace(tzinfo=timezone.utc)
                if expires <= datetime.now(timezone.utc):
                    return None
                user.email_verified = True
                user.verification_token = None
                user.verification_token_digest = None
                user.verification_expires_at = None
                self._save()
                return user
        return None

    def issue_verification_token(self, user: Recruiter) -> str:
        user.verification_token = token_urlsafe(32)
        user.verification_token_digest = self._digest(user.verification_token)
        user.verification_expires_at = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
        self._save()
        return user.verification_token

    def issue_password_reset_token(self, user: Recruiter) -> str:
        token = token_urlsafe(32)
        user.password_reset_token_digest = self._digest(token)
        user.password_reset_expires_at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self._save()
        return token

    def reset_password(self, token: str, password: str) -> bool:
        digest = self._digest(token)
        for user in self._users_by_id.values():
            if user.password_reset_token_digest != digest:
                continue
            try:
                expires = datetime.fromisoformat(user.password_reset_expires_at or '')
            except ValueError:
                return False
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= datetime.now(timezone.utc):
                return False
            user.password_hash = generate_password_hash(password)
            user.password_reset_token_digest = None
            user.password_reset_expires_at = None
            self._save()
            return True
        return False

    def get_by_id(self, recruiter_id: str) -> Recruiter | None:
        return self._users_by_id.get(recruiter_id)


def get_recruiter_service() -> RecruiterService:
    service = current_app.extensions.get('recruiter_service')
    if service is None:
        service = RecruiterService(current_app.extensions.get('state_store'))
        current_app.extensions['recruiter_service'] = service
    return service
