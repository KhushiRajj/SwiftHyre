import pytest
import json
from unittest.mock import MagicMock, patch

from swifthire.ai.cloud_provider import CloudModelProvider
from swifthire.screening.extractor import ExtractionError, ResumeExtractor
from swifthire.screening.matcher import ResumeMatcher
from swifthire.screening.schemas import CriterionResult, MatchResult


def test_resume_extraction_and_match_schema_validation():
    extractor = ResumeExtractor()
    text_pdf = b'%PDF-1.4\nBT\n/F1 12 Tf\n(John Doe) Tj\n(Lead Product Designer) Tj\nET\n%%EOF'
    assert extractor.extract(text_pdf) == 'John Doe\nLead Product Designer'

    encrypted_pdf = b'%PDF-1.4\n<< /Encrypt 42 0 R >>\n%%EOF'
    with pytest.raises(ExtractionError):
        extractor.extract(encrypted_pdf)

    valid = MatchResult(
        score=84,
        criteria=[CriterionResult(name='Product leadership', score=84, evidence='Led roadmap planning', reason='Strong strategic fit')],
        summary='Strong fit for the role.',
    )
    assert valid.score == 84
    assert valid.criteria[0].name == 'Product leadership'

    with pytest.raises(ValueError):
        MatchResult(
            score=101,
            criteria=[CriterionResult(name='Product leadership', score=84, evidence='Led roadmap planning', reason='Strong strategic fit')],
            summary='Too high.',
        )

    class FailingProvider:
        def complete(self, *args, **kwargs):
            raise TimeoutError('provider timed out')

    matcher = ResumeMatcher(provider=FailingProvider())
    result = matcher.match('Design product experiences', 'John Doe was a product leader.')
    assert result.status == 'screening_failed'
    assert result.score is None
    assert 'failed' in result.summary.lower()


def test_configured_model_provider_parses_model_result_without_network():
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps({
        'choices': [{
            'message': {'content': json.dumps({
                'score': 73,
                'criteria': [{
                    'name': 'Relevant experience',
                    'score': 73,
                    'evidence': 'Led a design team.',
                    'reason': 'The resume supports this requirement.',
                }],
                'summary': 'Relevant evidence found.',
            })},
        }],
    }).encode('utf-8')
    provider = CloudModelProvider(
        endpoint='https://model.example/v1/chat/completions',
        api_key='local-test-key',
        model='test-model',
    )

    with patch('swifthire.ai.cloud_provider.urlopen', return_value=response):
        result = ResumeMatcher(provider=provider).match('Design leadership', 'Led a design team.')

    assert result.score == 73
    assert result.criteria[0].name == 'Relevant experience'
    assert result.summary == 'Relevant evidence found.'


def test_model_provider_reads_environment_configuration(monkeypatch):
    monkeypatch.setenv('SWIFTHYRE_MODEL_ENDPOINT', 'https://model.example/v1/chat/completions')
    monkeypatch.setenv('SWIFTHYRE_MODEL_API_KEY', 'local-test-key')
    monkeypatch.setenv('SWIFTHYRE_MODEL_NAME', 'test-model')

    provider = CloudModelProvider()

    assert provider.configured


def test_worker_process_one_reloads_sqlite_services_for_newly_created_jobs_and_applications(monkeypatch, tmp_path):
    from io import BytesIO
    from swifthire import create_app
    from swifthire.applications.service import get_application_service
    from swifthire.jobs.service import get_job_service
    from swifthire.screening import worker

    db_path = str(tmp_path / 'shared.sqlite3')
    config = {
        'TESTING': True,
        'SECRET_KEY': 'sqlite-worker-secret',
        'DATABASE_URL': '',
        'SWIFTHYRE_DATA_PATH': db_path,
        'SWIFTHYRE_CV_UPLOAD_PATH': str(tmp_path / 'cv'),
        'SWIFTHYRE_DOCUMENT_UPLOAD_PATH': str(tmp_path / 'docs'),
        'SWIFTHYRE_MODEL_ENDPOINT': 'https://model.example/v1/chat/completions',
        'SWIFTHYRE_MODEL_API_KEY': 'test-key',
        'SWIFTHYRE_MODEL_NAME': 'test-model',
    }
    # Worker starts BEFORE the job and application are created in the web process
    worker_app = create_app(config)
    web_app = create_app(config)

    with web_app.app_context():
        job = get_job_service().create_job(
            recruiter_id='rec-1',
            title='Backend Engineer',
            description='Build Python APIs.',
            status='published',
            public_slug='backend-eng-sqlite',
        )
        app_svc = get_application_service()
        application = app_svc.submit_application(
            job=job,
            applicant_name='Ada Lovelace',
            email='ada@example.com',
            cv_file=BytesIO(b'%PDF-1.4\n%%EOF'),
            content_type='application/pdf',
        )
        application.resume_extracted_text = 'Built Python APIs.'
        app_svc.save()
        queue_item = web_app.extensions['screening_queue'].enqueue(job.id, application.id)

    class FakeModelProvider:
        configured = True

        def __init__(self, **_kwargs) -> None:
            pass

        def complete(self, **_kwargs) -> dict:
            return {
                'score': 90,
                'summary': 'Strong match.',
                'criteria': [{'name': 'Python', 'score': 90, 'evidence': 'Built Python APIs.', 'reason': 'Matches JD.'}],
            }

    monkeypatch.setattr(worker, 'CloudModelProvider', FakeModelProvider)

    assert worker.process_one(worker_app) is True
    completed = worker_app.extensions['screening_queue'].completed_results(job.id)
    assert len(completed) == 1
    assert completed[0]['id'] == queue_item['id']
    assert completed[0]['status'] == 'completed'
    assert completed[0]['result']['score'] == 90

    worker_app.extensions['screening_queue'].close()
    worker_app.extensions['state_store'].close()
    web_app.extensions['screening_queue'].close()
    web_app.extensions['state_store'].close()


def test_cloud_model_provider_sends_explicit_user_agent_header():
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps({
        'choices': [{'message': {'content': '{"score": 80, "criteria": [], "summary": "Good"}'}}],
    }).encode('utf-8')
    provider = CloudModelProvider(
        endpoint='https://api.groq.com/openai/v1/chat/completions',
        api_key='test-key',
        model='openai/gpt-oss-120b',
    )

    with patch('swifthire.ai.cloud_provider.urlopen', return_value=response) as urlopen:
        provider.complete(job_description='Python role', resume_text='Python dev')

    request = urlopen.call_args.args[0]
    headers = {k.lower(): v for k, v in request.header_items()}
    assert headers.get('user-agent', '').startswith('SwiftHyre/')
