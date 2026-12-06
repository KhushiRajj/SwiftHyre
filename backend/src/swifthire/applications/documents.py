from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from flask import current_app

from ..storage import build_file_storage


@dataclass
class ApplicantDocument:
    id: str
    applicant_id: str
    filename: str
    object_key: str
    size_bytes: int
    created_at: str

    @classmethod
    def create(cls, applicant_id: str, filename: str, object_key: str, size_bytes: int) -> 'ApplicantDocument':
        return cls(str(uuid4()), applicant_id, filename, object_key, size_bytes, datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return {'id': self.id, 'filename': self.filename, 'size_bytes': self.size_bytes, 'created_at': self.created_at}


class ApplicantDocumentService:
    def __init__(self, state_store=None) -> None:
        self._state_store = state_store
        stored = state_store.load('applicant_documents') if state_store else None
        stored = stored or {}
        self._storage = build_file_storage(
            current_app.config,
            current_app.config.get('SWIFTHYRE_DOCUMENT_UPLOAD_PATH', 'instance/private_uploads/documents'),
            prefix='documents/',
            legacy_objects=stored.get('files', {}),
        )
        self._documents = {item['id']: ApplicantDocument(**item) for item in stored.get('items', [])}

    def list_for_applicant(self, applicant_id: str) -> list[ApplicantDocument]:
        return sorted((item for item in self._documents.values() if item.applicant_id == applicant_id), key=lambda item: item.created_at, reverse=True)

    def get_for_applicant(self, document_id: str, applicant_id: str) -> ApplicantDocument | None:
        document = self._documents.get(document_id)
        return document if document and document.applicant_id == applicant_id else None

    def add(self, applicant_id: str, filename: str, file, content_type: str) -> ApplicantDocument:
        stored = self._storage.save(file, content_type)
        document = ApplicantDocument.create(applicant_id, filename, stored.object_key, stored.size_bytes)
        self._documents[document.id] = document
        self._save()
        return document

    def read(self, document: ApplicantDocument) -> bytes | None:
        return self._storage.read(document.object_key)

    def delete(self, document: ApplicantDocument) -> None:
        self._documents.pop(document.id, None)
        self._storage.delete(document.object_key)
        self._save()

    def _save(self) -> None:
        if self._state_store:
            self._state_store.save('applicant_documents', {
                'items': [vars(item) for item in self._documents.values()],
            })


def get_applicant_document_service() -> ApplicantDocumentService:
    service = current_app.extensions.get('applicant_document_service')
    if service is None:
        service = ApplicantDocumentService(current_app.extensions.get('state_store'))
        current_app.extensions['applicant_document_service'] = service
    return service
