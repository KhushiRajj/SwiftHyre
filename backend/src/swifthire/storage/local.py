from __future__ import annotations

import base64
import os
import re
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from .base import CVStorage, StorageError, StoredObject

MAX_CV_BYTES = 10 * 1024 * 1024
_OBJECT_NAME = re.compile(r'^[0-9a-fA-F-]{36}\.pdf$')


class LocalFileStorage(CVStorage):
    """Private durable file storage for local and single-host deployments."""

    def __init__(self, upload_directory: str, legacy_objects: dict[str, str] | None = None) -> None:
        self.root = Path(upload_directory).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            if os.name != 'nt':
                self.root.chmod(0o700)
        except OSError as exc:
            raise StorageError('Could not secure the private upload directory.') from exc
        for object_key, encoded in (legacy_objects or {}).items():
            if self._path_for(object_key).exists():
                continue
            try:
                data = base64.b64decode(encoded, validate=True)
            except (ValueError, TypeError) as exc:
                raise StorageError('An existing private upload could not be migrated from the database.') from exc
            self._write(object_key, data)

    def _path_for(self, object_key: str) -> Path:
        if not isinstance(object_key, str) or not _OBJECT_NAME.fullmatch(object_key):
            raise StorageError('Invalid private object key.')
        target = (self.root / object_key).resolve()
        if target.parent != self.root:
            raise StorageError('Invalid private object path.')
        return target

    def _write(self, object_key: str, data: bytes) -> None:
        target = self._path_for(object_key)
        try:
            with target.open('xb') as output:
                output.write(data)
            if os.name != 'nt':
                target.chmod(0o600)
        except FileExistsError:
            return
        except OSError as exc:
            target.unlink(missing_ok=True)
            raise StorageError('Could not store the private upload.') from exc

    def save(self, file: BinaryIO, content_type: str) -> StoredObject:
        data = file.read(MAX_CV_BYTES + 1)
        if not isinstance(data, (bytes, bytearray)):
            data = bytes(data)
        if not data:
            raise StorageError('Uploaded CV is empty.')
        if len(data) > MAX_CV_BYTES:
            raise StorageError('Please upload a PDF file under 10 MiB.')
        normalized_type = (content_type or 'application/pdf').lower()
        if normalized_type not in {'application/pdf', 'application/octet-stream'} and not normalized_type.endswith('/pdf'):
            raise StorageError('Please upload a PDF file under 10 MiB.')
        object_key = f'{uuid4()}.pdf'
        self._write(object_key, bytes(data))
        return StoredObject(object_key, 'application/pdf', len(data))

    def read(self, object_key: str) -> bytes | None:
        target = self._path_for(object_key)
        try:
            return target.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise StorageError('Could not read the private upload.') from exc

    def delete(self, object_key: str) -> None:
        target = self._path_for(object_key)
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError('Could not delete the private upload.') from exc
