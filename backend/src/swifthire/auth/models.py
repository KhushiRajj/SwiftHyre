from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from uuid import uuid4

from werkzeug.security import check_password_hash, generate_password_hash


@dataclass
class Recruiter:
    id: str
    name: str
    email: str
    password_hash: str
    role: str = 'recruiter'
    email_verified: bool = True
    company_name: str = ''
    verification_token: str | None = None
    verification_token_digest: str | None = None
    verification_expires_at: str | None = None
    password_reset_token_digest: str | None = None
    password_reset_expires_at: str | None = None

    @classmethod
    def create(cls, name: str, email: str, password: str, role: str = 'recruiter', verified: bool = False, company_name: str = '') -> 'Recruiter':
        return cls(
            id=str(uuid4()),
            name=name.strip(),
            email=email.strip().lower(),
            password_hash=generate_password_hash(password),
            role=role,
            email_verified=verified,
            company_name=company_name.strip(),
            verification_token=None if verified else token_urlsafe(32),
            verification_expires_at=None if verified else (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(),
        )

    def verify_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def to_public_dict(self) -> dict[str, str | bool]:
        return {
            'id': self.id,
            'name': self.name,
            'email': self.email,
            'role': self.role,
            'email_verified': self.email_verified,
            'company_name': self.company_name,
        }
