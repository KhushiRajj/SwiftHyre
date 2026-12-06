from __future__ import annotations

from typing import Any, BinaryIO
from uuid import uuid4

from .base import CVStorage, StorageError, StoredObject

MAX_CV_BYTES = 10 * 1024 * 1024


def _s3_error_code(exc: Exception) -> str | None:
    response = getattr(exc, 'response', None)
    if isinstance(response, dict):
        error = response.get('Error')
        if isinstance(error, dict):
            code = error.get('Code')
            if code is not None:
                return str(code)
    return None


class S3CVStorage(CVStorage):
    """S3-compatible private object storage (e.g. Supabase Storage S3)."""

    def __init__(
        self,
        bucket: str,
        endpoint_url: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = 'us-east-1',
        prefix: str = '',
        client: Any = None,
    ) -> None:
        self.bucket = bucket
        self.endpoint_url = endpoint_url
        self.region = region or 'us-east-1'
        normalized_prefix = prefix.strip('/')
        self.prefix = f'{normalized_prefix}/' if normalized_prefix else ''
        self._access_key_id = access_key_id
        self._secret_access_key = secret_access_key
        self._client = client

    def __repr__(self) -> str:
        return f"S3CVStorage(bucket={self.bucket!r}, region={self.region!r}, prefix={self.prefix!r})"

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:
                raise StorageError('boto3 is required for S3 storage.') from exc

            self._client = boto3.client(
                's3',
                endpoint_url=self.endpoint_url,
                region_name=self.region,
                aws_access_key_id=self._access_key_id,
                aws_secret_access_key=self._secret_access_key,
                config=Config(s3={'addressing_style': 'path'}),
            )
        return self._client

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

        object_key = f'{self.prefix}{uuid4()}.pdf'
        payload = bytes(data)
        try:
            self._get_client().put_object(
                Bucket=self.bucket,
                Key=object_key,
                Body=payload,
                ContentType='application/pdf',
            )
        except Exception as exc:
            raise StorageError('Could not store the private upload.') from exc
        return StoredObject(object_key=object_key, content_type='application/pdf', size_bytes=len(payload))

    def read(self, object_key: str) -> bytes | None:
        if not isinstance(object_key, str) or not object_key.strip():
            raise StorageError('Invalid private object key.')
        try:
            response = self._get_client().get_object(Bucket=self.bucket, Key=object_key)
            body = response['Body']
            try:
                return body.read()
            finally:
                close = getattr(body, 'close', None)
                if callable(close):
                    close()
        except Exception as exc:
            if _s3_error_code(exc) in {'NoSuchKey', '404', 'NotFound'}:
                return None
            raise StorageError('Could not read the private upload.') from exc

    def delete(self, object_key: str) -> None:
        if not isinstance(object_key, str) or not object_key.strip():
            raise StorageError('Invalid private object key.')
        try:
            self._get_client().delete_object(Bucket=self.bucket, Key=object_key)
        except Exception as exc:
            raise StorageError('Could not delete the private upload.') from exc
