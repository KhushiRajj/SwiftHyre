from __future__ import annotations

from io import BytesIO
import re
import sys
from types import SimpleNamespace

import pytest

from swifthire import create_app
from swifthire.applications.documents import get_applicant_document_service
from swifthire.storage import S3CVStorage, build_file_storage
from swifthire.storage.base import StorageError, StoredObject
from swifthire.storage.local import LocalFileStorage


class FakeS3Error(Exception):
    def __init__(self, code: str, message: str = 'S3 error') -> None:
        super().__init__(message)
        self.response = {'Error': {'Code': code, 'Message': message}}


class FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], dict] = {}
        self.calls: list[tuple[str, dict]] = []
        self.get_error: Exception | None = None
        self.put_error: Exception | None = None
        self.delete_error: Exception | None = None

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> dict:
        self.calls.append(('put_object', {'Bucket': Bucket, 'Key': Key, 'Body': Body, 'ContentType': ContentType}))
        if self.put_error is not None:
            raise self.put_error
        self.objects[(Bucket, Key)] = {'Body': Body, 'ContentType': ContentType}
        return {'ETag': '"fake-etag"'}

    def get_object(self, *, Bucket: str, Key: str) -> dict:
        self.calls.append(('get_object', {'Bucket': Bucket, 'Key': Key}))
        if self.get_error is not None:
            raise self.get_error
        item = self.objects.get((Bucket, Key))
        if item is None:
            raise FakeS3Error('NoSuchKey', 'The specified key does not exist.')
        return {'Body': BytesIO(item['Body']), 'ContentType': item['ContentType']}

    def delete_object(self, *, Bucket: str, Key: str) -> dict:
        self.calls.append(('delete_object', {'Bucket': Bucket, 'Key': Key}))
        if self.delete_error is not None:
            raise self.delete_error
        self.objects.pop((Bucket, Key), None)
        return {}


def _make_storage(client: FakeS3Client, prefix: str = 'cv/') -> S3CVStorage:
    return S3CVStorage(
        bucket='swifthire-uploads',
        endpoint_url='https://example.supabase.co/storage/v1/s3',
        access_key_id='test-access-key',
        secret_access_key='test-secret-key',
        region='ap-south-1',
        prefix=prefix,
        client=client,
    )


def test_s3_storage_save_validates_and_uploads_pdf():
    client = FakeS3Client()
    storage = _make_storage(client, prefix='cv/')

    with pytest.raises(StorageError, match='empty'):
        storage.save(BytesIO(b''), 'application/pdf')

    with pytest.raises(StorageError, match='PDF'):
        storage.save(BytesIO(b'plain text'), 'text/plain')

    too_large = b'a' * (10 * 1024 * 1024 + 1)
    with pytest.raises(StorageError, match='10 MiB'):
        storage.save(BytesIO(too_large), 'application/pdf')

    pdf_bytes = b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF'
    stored = storage.save(BytesIO(pdf_bytes), 'application/pdf')

    assert isinstance(stored, StoredObject)
    assert re.fullmatch(r'cv/[0-9a-fA-F-]{36}\.pdf', stored.object_key)
    assert stored.content_type == 'application/pdf'
    assert stored.size_bytes == len(pdf_bytes)
    assert client.objects[('swifthire-uploads', stored.object_key)]['Body'] == pdf_bytes
    assert client.objects[('swifthire-uploads', stored.object_key)]['ContentType'] == 'application/pdf'


def test_s3_storage_read_handles_existing_missing_and_error_cases():
    client = FakeS3Client()
    storage = _make_storage(client, prefix='cv/')

    pdf_bytes = b'%PDF-1.4\n%%EOF'
    stored = storage.save(BytesIO(pdf_bytes), 'application/pdf')

    assert storage.read(stored.object_key) == pdf_bytes
    assert storage.read('cv/00000000-0000-0000-0000-000000000000.pdf') is None

    client.get_error = FakeS3Error('404', 'Not Found')
    assert storage.read(stored.object_key) is None

    client.get_error = FakeS3Error('AccessDenied', 'Access Denied')
    with pytest.raises(StorageError):
        storage.read(stored.object_key)

    client.get_error = RuntimeError('connection reset')
    with pytest.raises(StorageError):
        storage.read(stored.object_key)


def test_s3_storage_delete_calls_client_and_wraps_errors():
    client = FakeS3Client()
    storage = _make_storage(client, prefix='documents/')

    stored = storage.save(BytesIO(b'%PDF-1.4\n%%EOF'), 'application/pdf')
    assert ('swifthire-uploads', stored.object_key) in client.objects

    storage.delete(stored.object_key)
    assert ('swifthire-uploads', stored.object_key) not in client.objects
    assert ('delete_object', {'Bucket': 'swifthire-uploads', 'Key': stored.object_key}) in client.calls

    client.delete_error = FakeS3Error('AccessDenied', 'Access Denied')
    with pytest.raises(StorageError):
        storage.delete(stored.object_key)

    client.delete_error = RuntimeError('unexpected failure')
    with pytest.raises(StorageError):
        storage.delete(stored.object_key)


def test_build_file_storage_selects_local_or_s3_and_validates_config(tmp_path):
    local = build_file_storage({'S3_BUCKET': ''}, str(tmp_path), prefix='cv/')
    assert isinstance(local, LocalFileStorage)

    incomplete_configs = [
        {'S3_BUCKET': 'bucket-only'},
        {'S3_BUCKET': 'b', 'S3_ENDPOINT_URL': 'https://s3.example.test'},
        {
            'S3_BUCKET': 'b',
            'S3_ENDPOINT_URL': 'https://s3.example.test',
            'S3_ACCESS_KEY_ID': 'key-id',
        },
        {
            'S3_BUCKET': 'b',
            'S3_ENDPOINT_URL': 'https://s3.example.test',
            'S3_SECRET_ACCESS_KEY': 'super-secret-value',
        },
    ]
    for cfg in incomplete_configs:
        with pytest.raises(StorageError) as exc_info:
            build_file_storage(cfg, str(tmp_path), prefix='cv/')
        assert 'super-secret-value' not in str(exc_info.value)

    s3_storage = build_file_storage(
        {
            'S3_BUCKET': 'swifthire-uploads',
            'S3_ENDPOINT_URL': 'https://example.supabase.co/storage/v1/s3',
            'S3_REGION': 'eu-central-1',
            'S3_ACCESS_KEY_ID': 'access-key',
            'S3_SECRET_ACCESS_KEY': 'secret-key',
        },
        str(tmp_path),
        prefix='cv/',
    )
    assert isinstance(s3_storage, S3CVStorage)
    assert s3_storage.bucket == 'swifthire-uploads'
    assert s3_storage.endpoint_url == 'https://example.supabase.co/storage/v1/s3'
    assert s3_storage.region == 'eu-central-1'
    assert s3_storage.prefix == 'cv/'


def test_s3_storage_lazily_creates_boto3_client(monkeypatch):
    fake_client = FakeS3Client()
    captured: dict = {}

    class FakeConfig:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs

    def fake_boto3_client(service_name: str, **kwargs):
        captured['service_name'] = service_name
        captured['kwargs'] = kwargs
        return fake_client

    monkeypatch.setitem(sys.modules, 'boto3', SimpleNamespace(client=fake_boto3_client))
    monkeypatch.setitem(sys.modules, 'botocore', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'botocore.config', SimpleNamespace(Config=FakeConfig))

    storage = S3CVStorage(
        bucket='swifthire-uploads',
        endpoint_url='https://example.supabase.co/storage/v1/s3',
        access_key_id='access-key',
        secret_access_key='secret-key',
        region='us-west-2',
        prefix='cv/',
    )
    assert captured == {}

    stored = storage.save(BytesIO(b'%PDF-1.4\n%%EOF'), 'application/pdf')
    assert captured['service_name'] == 's3'
    assert captured['kwargs']['endpoint_url'] == 'https://example.supabase.co/storage/v1/s3'
    assert captured['kwargs']['region_name'] == 'us-west-2'
    assert captured['kwargs']['aws_access_key_id'] == 'access-key'
    assert captured['kwargs']['aws_secret_access_key'] == 'secret-key'
    assert captured['kwargs']['config'].kwargs == {'s3': {'addressing_style': 'path'}}
    assert storage.read(stored.object_key) == b'%PDF-1.4\n%%EOF'


def test_application_and_document_services_use_build_file_storage():
    with pytest.raises(StorageError):
        create_app({'TESTING': True, 'SECRET_KEY': 'test-secret', 'S3_BUCKET': 'incomplete-bucket'})

    app = create_app(
        {
            'TESTING': True,
            'SECRET_KEY': 'test-secret',
            'S3_BUCKET': 'swifthire-uploads',
            'S3_ENDPOINT_URL': 'https://example.supabase.co/storage/v1/s3',
            'S3_REGION': 'us-east-1',
            'S3_ACCESS_KEY_ID': 'access-key',
            'S3_SECRET_ACCESS_KEY': 'secret-key',
        }
    )

    app_storage = app.extensions['application_service']._storage
    assert isinstance(app_storage, S3CVStorage)
    assert app_storage.prefix == 'cv/'

    with app.app_context():
        doc_storage = get_applicant_document_service()._storage
    assert isinstance(doc_storage, S3CVStorage)
    assert doc_storage.prefix == 'documents/'
