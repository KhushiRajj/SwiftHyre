from __future__ import annotations

from copy import deepcopy
from io import BytesIO
from threading import RLock
from uuid import uuid4

import pytest

import swifthire
import swifthire.postgres_persistence
from swifthire import create_app
from swifthire.applications.service import get_application_service
from swifthire.jobs.service import get_job_service
from swifthire.persistence import StateStore
from swifthire.screening import worker
from swifthire.screening.queue import ScreeningQueue


class FakePostgresBackend:
    """Shared in-memory backing storage simulating cross-process Postgres state."""

    def __init__(self) -> None:
        self.namespaces: dict[str, object] = {}
        self.queue_items: list[dict] = []


class FakePostgresStateStore:
    def __init__(self, dsn: str, backend: FakePostgresBackend | None = None) -> None:
        self.dsn = dsn
        self._backend = backend or FakePostgresBackend()
        self.lock = RLock()
        self.closed = False

    def load(self, name: str):
        with self.lock:
            value = self._backend.namespaces.get(name)
            return deepcopy(value)

    def save(self, name: str, value) -> None:
        with self.lock:
            self._backend.namespaces[name] = deepcopy(value)

    def save_many(self, updates: dict[str, object]) -> None:
        with self.lock:
            for name, value in updates.items():
                self._backend.namespaces[name] = deepcopy(value)

    def close(self) -> None:
        self.closed = True


class FakePostgresScreeningQueue:
    def __init__(self, dsn: str, backend: FakePostgresBackend | None = None) -> None:
        self.dsn = dsn
        self._backend = backend or FakePostgresBackend()
        self.closed = False

    def enqueue(self, job_id: str, application_id: str) -> dict:
        for item in self._backend.queue_items:
            if (
                item['job_id'] == job_id
                and item['application_id'] == application_id
                and item['status'] in {'queued', 'processing'}
            ):
                return dict(item)
        item = {
            'id': str(uuid4()),
            'job_id': job_id,
            'application_id': application_id,
            'status': 'queued',
            'attempts': 0,
            'error': None,
            'result': None,
        }
        self._backend.queue_items.append(item)
        return dict(item)

    def claim_next(self, stale_after_minutes: int = 15) -> dict | None:
        for item in self._backend.queue_items:
            if item['status'] == 'queued':
                item['status'] = 'processing'
                item['attempts'] += 1
                return dict(item)
        return None

    def finish(self, item_id: str, result: dict) -> None:
        for item in self._backend.queue_items:
            if item['id'] == item_id:
                item['status'] = 'completed'
                item['error'] = None
                item['result'] = deepcopy(result)
                return

    def fail(self, item_id: str, error: str, retry: bool = False, result: dict | None = None) -> None:
        for item in self._backend.queue_items:
            if item['id'] == item_id:
                item['status'] = 'queued' if retry else 'failed'
                item['error'] = error
                item['result'] = deepcopy(result)
                return

    def completed_results(self, job_id: str | None = None) -> list[dict]:
        return [
            dict(item)
            for item in self._backend.queue_items
            if item['status'] in {'completed', 'failed'}
            and item['result'] is not None
            and (job_id is None or item['job_id'] == job_id)
        ]

    def close(self) -> None:
        self.closed = True


def _patch_postgres_classes(monkeypatch, backend: FakePostgresBackend):
    def make_store(dsn: str):
        return FakePostgresStateStore(dsn, backend=backend)

    def make_queue(dsn: str):
        return FakePostgresScreeningQueue(dsn, backend=backend)

    monkeypatch.setattr(swifthire, 'PostgresStateStore', make_store, raising=False)
    monkeypatch.setattr(swifthire, 'PostgresScreeningQueue', make_queue, raising=False)
    monkeypatch.setattr(swifthire.postgres_persistence, 'PostgresStateStore', make_store)
    monkeypatch.setattr(swifthire.postgres_persistence, 'PostgresScreeningQueue', make_queue)


def test_create_app_uses_postgres_store_and_clears_services_on_teardown(monkeypatch):
    backend = FakePostgresBackend()
    _patch_postgres_classes(monkeypatch, backend)

    dsn = 'postgresql://user:pass@localhost:5432/db'
    app = create_app({'DATABASE_URL': dsn, 'TESTING': True})

    state_store = app.extensions['state_store']
    screening_queue = app.extensions['screening_queue']
    assert isinstance(state_store, FakePostgresStateStore)
    assert not isinstance(state_store, StateStore)
    assert state_store.dsn == dsn

    assert isinstance(screening_queue, FakePostgresScreeningQueue)
    assert not isinstance(screening_queue, ScreeningQueue)
    assert screening_queue.dsn == dsn

    with app.app_context():
        job_service = get_job_service()
        app_service = get_application_service()
        assert job_service is app.extensions['job_service']
        assert app_service is app.extensions['application_service']
        app.extensions['custom_service'] = object()

    assert not any(key.endswith('_service') for key in app.extensions)
    assert app.extensions['state_store'] is state_store
    assert app.extensions['screening_queue'] is screening_queue
    assert 'email_sender' in app.extensions


def test_create_app_propagates_postgres_error_without_sqlite_fallback(monkeypatch):
    def failing_store(dsn: str):
        raise RuntimeError('database unreachable')

    monkeypatch.setattr(swifthire, 'PostgresStateStore', failing_store, raising=False)
    monkeypatch.setattr(swifthire.postgres_persistence, 'PostgresStateStore', failing_store)

    with pytest.raises(RuntimeError, match='database unreachable'):
        create_app({'DATABASE_URL': 'postgresql://user:secret-pass@localhost:5432/db', 'TESTING': True})


def test_create_app_keeps_sqlite_and_cached_services_when_database_url_blank(tmp_path):
    app = create_app({'DATABASE_URL': '   ', 'TESTING': True, 'SWIFTHYRE_DATA_PATH': str(tmp_path / 'local.sqlite3')})
    assert isinstance(app.extensions['state_store'], StateStore)
    assert isinstance(app.extensions['screening_queue'], ScreeningQueue)

    with app.app_context():
        _ = get_job_service()
        assert 'job_service' in app.extensions

    assert 'job_service' in app.extensions
    app.extensions['screening_queue'].close()
    app.extensions['state_store'].close()


def test_cross_worker_requests_read_fresh_postgres_state(monkeypatch, tmp_path):
    backend = FakePostgresBackend()
    _patch_postgres_classes(monkeypatch, backend)

    config = {
        'DATABASE_URL': 'postgresql://user:pass@localhost:5432/db',
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'SWIFTHYRE_CV_UPLOAD_PATH': str(tmp_path / 'cv'),
        'SWIFTHYRE_DOCUMENT_UPLOAD_PATH': str(tmp_path / 'docs'),
    }
    web_worker_a = create_app(config)
    web_worker_b = create_app(config)

    # Prime worker B's cache via a public request before worker A creates a job.
    assert web_worker_b.test_client().get('/api/public/jobs').get_json() == []

    with web_worker_a.app_context():
        created = get_job_service().create_job(
            recruiter_id='rec-1',
            title='Backend Engineer',
            description='Build APIs with Python and Postgres.',
            status='published',
            public_slug='backend-engineer',
        )

    resp = web_worker_b.test_client().get('/api/public/jobs')
    assert resp.status_code == 200
    jobs = resp.get_json()
    assert [job['id'] for job in jobs] == [created.id]


def test_worker_process_one_clears_stale_services_when_database_url_set(monkeypatch, tmp_path):
    backend = FakePostgresBackend()
    _patch_postgres_classes(monkeypatch, backend)

    config = {
        'DATABASE_URL': 'postgresql://user:pass@localhost:5432/db',
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'SWIFTHYRE_CV_UPLOAD_PATH': str(tmp_path / 'cv'),
        'SWIFTHYRE_DOCUMENT_UPLOAD_PATH': str(tmp_path / 'docs'),
    }
    web_app = create_app(config)
    worker_app = create_app(config)

    # Simulate stale cached services living in worker_app.extensions before new records exist.
    with worker_app.app_context():
        stale_jobs = get_job_service()
        stale_apps = get_application_service()
    worker_app.extensions['job_service'] = stale_jobs
    worker_app.extensions['application_service'] = stale_apps

    # Another process (web_app) creates a published job, an application with extracted CV text, and enqueues screening.
    with web_app.app_context():
        job = get_job_service().create_job(
            recruiter_id='rec-1',
            title='Platform Engineer',
            description='Python Postgres AWS',
            status='published',
            public_slug='platform-engineer',
        )
        app_svc = get_application_service()
        application = app_svc.submit_application(
            job=job,
            applicant_name='Ada Lovelace',
            email='ada@example.com',
            cv_file=BytesIO(b'%PDF-1.4\n%%EOF'),
            content_type='application/pdf',
        )
        application.resume_extracted_text = 'Experienced in Python, Postgres, and AWS.'
        app_svc.save()
        queue_item = web_app.extensions['screening_queue'].enqueue(job.id, application.id)

    class FakeModelProvider:
        configured = True

        def __init__(self, **_kwargs) -> None:
            pass

        def complete(self, *, job_description: str, resume_text: str, **_kwargs) -> dict:
            assert 'Platform Engineer' in job_description
            assert 'Postgres' in resume_text
            return {
                'score': 90,
                'summary': 'Strong match for Platform Engineer.',
                'criteria': [
                    {
                        'name': 'Backend Stack',
                        'score': 90,
                        'evidence': 'Python, Postgres, AWS',
                        'reason': 'Directly matches job requirements.',
                    }
                ],
            }

    monkeypatch.setattr(worker, 'CloudModelProvider', FakeModelProvider)

    assert worker.process_one(worker_app) is True
    completed = backend.queue_items[0]
    assert completed['id'] == queue_item['id']
    assert completed['status'] == 'completed'
    assert completed['result']['score'] == 90
    assert completed['result']['eligible'] is True
    assert not any(key.endswith('_service') for key in worker_app.extensions)
    assert worker.process_one(worker_app) is False


def test_concurrent_request_teardown_does_not_drop_in_flight_mutations(monkeypatch, tmp_path):
    from threading import Event, Thread

    backend = FakePostgresBackend()
    _patch_postgres_classes(monkeypatch, backend)
    app = create_app({
        'DATABASE_URL': 'postgresql://user:pass@localhost:5432/db',
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'SWIFTHYRE_CV_UPLOAD_PATH': str(tmp_path / 'cv'),
        'SWIFTHYRE_DOCUMENT_UPLOAD_PATH': str(tmp_path / 'docs'),
    })

    with app.app_context():
        job = get_job_service().create_job(
            recruiter_id='rec-1',
            title='Backend Engineer',
            description='Python and Postgres',
            status='published',
            public_slug='backend-engineer',
            stage_order=['online_assessment', 'coding_assessment', 'hr_round'],
        )
        app_svc = get_application_service()
        created = app_svc.submit_application(
            job=job,
            applicant_name='Ada Lovelace',
            email='ada@example.com',
            cv_file=BytesIO(b'%PDF-1.4\n%%EOF'),
            content_type='application/pdf',
        )
        created.current_stage = 'coding_assessment'
        app_svc.save()
        app_id = created.id

    health_done = Event()

    def run_health():
        assert app.test_client().get('/api/health').status_code == 200
        health_done.set()

    with app.test_request_context('/api/recruiter/test'):
        service = get_application_service()
        target = service.get_by_id(app_id)
        assert target is not None
        target.playlogix_assessment = {'provider_assessment_id': 'plx-123', 'status': 'invited'}
        target.playlogix_assessments = {'coding_assessment': target.playlogix_assessment}
        target.shortlist_email_status = 'sent'

        thread = Thread(target=run_health)
        thread.start()
        thread.join(timeout=5)
        assert health_done.is_set()

        get_application_service().save()

    with app.app_context():
        reloaded = get_application_service().get_by_id(app_id)
        assert reloaded is not None
        assert reloaded.playlogix_assessment == {'provider_assessment_id': 'plx-123', 'status': 'invited'}
        assert reloaded.shortlist_email_status == 'sent'


def test_create_app_preserves_advanced_coding_stage_without_shortlist_email(monkeypatch, tmp_path):
    backend = FakePostgresBackend()
    _patch_postgres_classes(monkeypatch, backend)
    config = {
        'DATABASE_URL': 'postgresql://user:pass@localhost:5432/db',
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'SWIFTHYRE_CV_UPLOAD_PATH': str(tmp_path / 'cv'),
        'SWIFTHYRE_DOCUMENT_UPLOAD_PATH': str(tmp_path / 'docs'),
    }
    app1 = create_app(config)
    with app1.app_context():
        job = get_job_service().create_job(
            recruiter_id='rec-1',
            title='Full Stack Developer',
            description='React and Python',
            status='published',
            public_slug='full-stack-developer',
            stage_order=['online_assessment', 'coding_assessment', 'hr_round'],
        )
        app_svc = get_application_service()
        created = app_svc.submit_application(
            job=job,
            applicant_name='Ada Lovelace',
            email='ada@example.com',
            cv_file=BytesIO(b'%PDF-1.4\n%%EOF'),
            content_type='application/pdf',
        )
        created.current_stage = 'coding_assessment'
        created.shortlist_email_status = None
        app_svc.save()
        app_id = created.id

    app2 = create_app(config)
    with app2.app_context():
        reloaded = get_application_service().get_by_id(app_id)
        assert reloaded is not None
        assert reloaded.current_stage == 'coding_assessment'
