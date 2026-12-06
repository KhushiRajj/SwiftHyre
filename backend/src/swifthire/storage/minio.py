from __future__ import annotations

import base64
from uuid import uuid4

from .base import CVStorage, StorageError, StoredObject


class MinioStorage(CVStorage):
    def __init__(self, bucket_name: str = 'swifthire-private', objects: dict[str, str] | None = None) -> None:
        self.bucket_name = bucket_name
        self._objects: dict[str, bytes] = {
            key: base64.b64decode(value) for key, value in (objects or {}).items()
        }

    def save(self, file, content_type: str) -> StoredObject:
        data = file.read()
        if not isinstance(data, (bytes, bytearray)):
            data = bytes(data)

        if len(data) == 0:
            raise StorageError('Uploaded CV is empty.')

        normalized_type = (content_type or 'application/pdf').lower()
        if normalized_type not in {'application/pdf', 'application/octet-stream'} and not normalized_type.endswith('/pdf'):
            raise StorageError('Please upload a PDF file under 10 MiB.')

        object_key = f'{uuid4()}.pdf'
        self._objects[object_key] = bytes(data)
        return StoredObject(
            object_key=object_key,
            content_type='application/pdf',
            size_bytes=len(data),
        )

    def read(self, object_key: str) -> bytes | None:
        data = self._objects.get(object_key)
        return bytes(data) if data is not None else None

    def delete(self, object_key: str) -> None:
        self._objects.pop(object_key, None)

    def export_objects(self) -> dict[str, str]:
        return {key: base64.b64encode(value).decode('ascii') for key, value in self._objects.items()}
