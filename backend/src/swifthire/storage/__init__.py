from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import CVStorage, StorageError, StoredObject
from .cloudinary import CloudinaryStorage
from .local import LocalFileStorage
from .minio import MinioStorage
from .s3 import S3CVStorage


def build_file_storage(
    config: Mapping[str, Any],
    local_path: str,
    prefix: str = '',
    legacy_objects: dict | None = None,
) -> CVStorage:
    """Build either S3CVStorage (when S3_BUCKET is configured) or LocalFileStorage."""
    bucket = str(config.get('S3_BUCKET') or '').strip()
    if not bucket:
        return LocalFileStorage(local_path, legacy_objects=legacy_objects)

    endpoint_url = str(config.get('S3_ENDPOINT_URL') or '').strip()
    access_key_id = str(config.get('S3_ACCESS_KEY_ID') or '').strip()
    secret_access_key = str(config.get('S3_SECRET_ACCESS_KEY') or '').strip()
    region = str(config.get('S3_REGION') or 'us-east-1').strip() or 'us-east-1'

    missing = [
        key
        for key, value in (
            ('S3_ENDPOINT_URL', endpoint_url),
            ('S3_ACCESS_KEY_ID', access_key_id),
            ('S3_SECRET_ACCESS_KEY', secret_access_key),
        )
        if not value
    ]
    if missing:
        raise StorageError(f"Incomplete S3 storage configuration; missing: {', '.join(missing)}.")

    return S3CVStorage(
        bucket=bucket,
        endpoint_url=endpoint_url,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        region=region,
        prefix=prefix,
    )


__all__ = [
    'CVStorage',
    'CloudinaryStorage',
    'LocalFileStorage',
    'MinioStorage',
    'S3CVStorage',
    'StorageError',
    'StoredObject',
    'build_file_storage',
]
