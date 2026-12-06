import io
import urllib.error
import pytest

from swifthire.coding.playlogix import PlaylogixClient, PlaylogixError
from swifthire.config import BaseConfig


def test_mock_create_and_fetch_assessment():
    client = PlaylogixClient(mode='mock')
    created = client.create_assessment(
        candidate_id='app-1',
        candidate_name='Ada Lovelace',
        difficulty_level='medium',
        dsa_count=2,
        aptitude=True,
    )
    assert created['provider_assessment_id'].startswith('plx-')
    assert created['assessment_link'].startswith('https://playlogix.mock/assessment/')
    result = client.fetch_results(created['provider_assessment_id'], mock_score=84)
    assert result['score'] == 84
    assert result['raw_format'] == 'json'


def test_parse_json_and_soap_results_and_reject_unsafe_xml():
    client = PlaylogixClient(mode='mock')
    json_res = client.parse_result_payload(
        '{"assessment_id":"plx-1","candidate_id":"app-1","score":88,"dsa_score":90,"aptitude_score":85,"summary":"Strong DSA"}',
        content_type='application/json',
    )
    assert json_res['score'] == 88
    assert json_res['provider_assessment_id'] == 'plx-1'
    assert json_res['details']['dsa_score'] == 90

    soap_xml = '''<?xml version="1.0" encoding="utf-8"?>
    <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
      <soap:Body>
        <AssessmentResult>
          <AssessmentId>plx-2</AssessmentId>
          <CandidateId>app-2</CandidateId>
          <Score>76</Score>
          <DsaScore>80</DsaScore>
          <Summary>Passed 2 DSA problems</Summary>
        </AssessmentResult>
      </soap:Body>
    </soap:Envelope>'''
    soap_res = client.parse_result_payload(soap_xml, content_type='text/xml')
    assert soap_res['score'] == 76
    assert soap_res['raw_format'] == 'soap'
    assert soap_res['candidate_id'] == 'app-2'
    assert soap_res['details']['dsa_score'] == 80

    with pytest.raises(PlaylogixError):
        client.parse_result_payload('<!DOCTYPE foo [<!ENTITY xxe "bad">]><Score>50</Score>', content_type='application/xml')

    with pytest.raises(PlaylogixError):
        client.parse_result_payload(b'<!doctype bar><Score>50</Score>', content_type='text/xml')


def test_parse_rejects_invalid_score_and_live_requires_config():
    client = PlaylogixClient(mode='mock')
    with pytest.raises(PlaylogixError):
        client.parse_result_payload('{"score": 140}', content_type='application/json')

    with pytest.raises(PlaylogixError):
        client.parse_result_payload('{"score": true}', content_type='application/json')

    with pytest.raises(PlaylogixError):
        client.parse_result_payload('<AssessmentResult><Score>abc</Score></AssessmentResult>', content_type='text/xml')

    live_client = PlaylogixClient(mode='live', base_url='', api_key='')
    with pytest.raises(PlaylogixError):
        live_client.create_assessment('app-1', 'Ada', 'medium', 2, True)


class _FakeResponse:
    def __init__(self, body: bytes, content_type: str = 'application/json') -> None:
        self._body = body
        self.headers = {'Content-Type': content_type}

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


def test_from_config_and_base_config_defaults():
    assert BaseConfig.PLAYLOGIX_MODE == 'mock'
    assert BaseConfig.PLAYLOGIX_FORMAT == 'json'
    assert hasattr(BaseConfig, 'PLAYLOGIX_BASE_URL')
    assert hasattr(BaseConfig, 'PLAYLOGIX_API_KEY')
    assert hasattr(BaseConfig, 'PLAYLOGIX_WEBHOOK_SECRET')

    client = PlaylogixClient.from_config({
        'PLAYLOGIX_MODE': 'live',
        'PLAYLOGIX_BASE_URL': 'https://api.playlogix.test/',
        'PLAYLOGIX_API_KEY': 'secret-key',
        'PLAYLOGIX_FORMAT': 'soap',
    })
    assert client.mode == 'live'
    assert client.base_url == 'https://api.playlogix.test'
    assert client.api_key == 'secret-key'
    assert client.response_format == 'soap'


def test_live_create_fetch_and_error_handling_never_fabricates():
    calls = []

    def fake_opener(request, timeout=15):
        calls.append((request.full_url, request.get_method(), request.get_header('Authorization'), timeout))
        if request.full_url.endswith('/assessments'):
            return _FakeResponse(
                b'{"provider_assessment_id":"plx-live-9","assessment_link":"https://playlogix.test/a/plx-live-9"}',
                'application/json',
            )
        return _FakeResponse(
            b'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body><Result><Score>92</Score><Summary>Great</Summary></Result></soap:Body></soap:Envelope>',
            'text/xml',
        )

    client = PlaylogixClient(
        mode='live',
        base_url='https://api.playlogix.test',
        api_key='plx-secret',
        response_format='json',
        http_opener=fake_opener,
    )
    created = client.create_assessment('app-9', 'Grace Hopper', 'hard', 3, True, candidate_email='grace@example.com')
    assert created == {
        'provider_assessment_id': 'plx-live-9',
        'assessment_link': 'https://playlogix.test/a/plx-live-9',
        'raw_format': 'json',
    }
    fetched = client.fetch_results('plx-live-9')
    assert fetched['score'] == 92
    assert fetched['raw_format'] == 'soap'
    assert calls[0][2] == 'Bearer plx-secret'

    def failing_opener(request, timeout=15):
        raise urllib.error.HTTPError(request.full_url, 502, 'Bad Gateway', {}, io.BytesIO(b'error'))

    failing_client = PlaylogixClient(
        mode='live',
        base_url='https://api.playlogix.test',
        api_key='plx-secret',
        http_opener=failing_opener,
    )
    with pytest.raises(PlaylogixError):
        failing_client.fetch_results('plx-live-9')


def test_parse_alternative_score_keys_float_rounding_and_summary_fallbacks():
    client = PlaylogixClient(mode='mock')

    total_score_res = client.parse_result_payload(
        '{"total_score": 81, "feedback": "Solid problem solving"}',
        content_type='application/json',
    )
    assert total_score_res['score'] == 81
    assert total_score_res['summary'] == 'Solid problem solving'

    pct_float_res = client.parse_result_payload(
        '{"percentage": 85.6, "status": "completed"}',
        content_type='application/json',
    )
    assert pct_float_res['score'] == 86
    assert pct_float_res['summary'] == 'completed'

    pct_str_res = client.parse_result_payload(
        '{"percentage": "85.6"}',
        content_type='application/json',
    )
    assert pct_str_res['score'] == 86

    soap_total = client.parse_result_payload(
        '<AssessmentResult><TotalScore>78.4</TotalScore><Feedback>Good edge cases</Feedback></AssessmentResult>',
        content_type='text/xml',
    )
    assert soap_total['score'] == 78
    assert soap_total['summary'] == 'Good edge cases'

    soap_pct = client.parse_result_payload(
        '<AssessmentResult><Percentage>91.5</Percentage><Status>passed</Status></AssessmentResult>',
        content_type='text/xml',
    )
    assert soap_pct['score'] == 92
    assert soap_pct['summary'] == 'passed'


def test_live_create_requires_candidate_email_and_sends_callback_url():
    captured = []

    def fake_opener(request, timeout=15):
        captured.append(request)
        return _FakeResponse(
            b'{"provider_assessment_id":"plx-live-1","assessment_link":"https://play-logix.vercel.app/assessment/plx-live-1"}',
            'application/json',
        )

    client = PlaylogixClient.from_config({
        'PLAYLOGIX_MODE': 'live',
        'PLAYLOGIX_BASE_URL': 'https://playlogix-rohit.duckdns.org/api/integrations/v1',
        'PLAYLOGIX_API_KEY': 'partner-key',
        'PLAYLOGIX_CALLBACK_URL': 'https://hiring.example/api/public/coding/playlogix/webhook',
    })
    client._http_opener = fake_opener

    with pytest.raises(PlaylogixError, match='candidate_email'):
        client.create_assessment(
            candidate_id='app-1',
            candidate_name='Ada Lovelace',
            difficulty_level='medium',
            dsa_count=2,
            aptitude=True,
        )

    created = client.create_assessment(
        candidate_id='app-1',
        candidate_name='Ada Lovelace',
        candidate_email='ada@example.com',
        difficulty_level='medium',
        dsa_count=2,
        aptitude=True,
    )
    assert created['provider_assessment_id'] == 'plx-live-1'
    import json
    sent_payload = json.loads(captured[0].data.decode('utf-8'))
    assert sent_payload['candidate_email'] == 'ada@example.com'
    assert sent_payload['callback_url'] == 'https://hiring.example/api/public/coding/playlogix/webhook'
    assert {k.lower(): v for k, v in captured[0].header_items()}.get('user-agent', '').startswith('SwiftHyre/')


def test_live_fetch_handles_pending_in_progress_cancelled_and_error_detail():
    responses = [
        _FakeResponse(b'{"assessment_id":"plx-1","candidate_id":"app-1","status":"in_progress","integrity_violation_count":1}'),
        _FakeResponse(b'{"assessment_id":"plx-1","candidate_id":"app-1","status":"cancelled","integrity_violation_count":5}'),
    ]

    def fake_opener(request, timeout=15):
        return responses.pop(0)

    client = PlaylogixClient(
        mode='live',
        base_url='https://api.playlogix.test',
        api_key='plx-secret',
        http_opener=fake_opener,
    )

    in_prog = client.fetch_results('plx-1')
    assert in_prog['status'] == 'in_progress'
    assert in_prog['score'] is None
    assert in_prog['details']['integrity_violation_count'] == 1

    cancelled = client.fetch_results('plx-1')
    assert cancelled['status'] == 'cancelled'
    assert cancelled['score'] is None
    assert cancelled['details']['integrity_violation_count'] == 5

    def error_opener(request, timeout=15):
        raise urllib.error.HTTPError(
            request.full_url,
            422,
            'Unprocessable Entity',
            {},
            io.BytesIO(b'{"detail":"Insufficient published problems."}'),
        )

    err_client = PlaylogixClient(
        mode='live',
        base_url='https://api.playlogix.test',
        api_key='plx-secret',
        http_opener=error_opener,
    )
    with pytest.raises(PlaylogixError, match='Insufficient published problems'):
        err_client.fetch_results('plx-1')

    # Live mode rejects unsupported values locally and accepts 'easy', 'medium', 'hard'
    with pytest.raises(PlaylogixError, match='easy.*medium.*hard'):
        err_client.create_assessment(
            candidate_id='app-1',
            candidate_name='Ada',
            candidate_email='ada@example.com',
            difficulty_level='extreme',
        )

    captured_live = []

    def live_easy_opener(request, timeout=15):
        captured_live.append(request)
        return _FakeResponse(
            b'{"provider_assessment_id":"plx-easy-1","assessment_link":"https://play-logix.vercel.app/assessment/plx-easy-1"}'
        )

    easy_client = PlaylogixClient(
        mode='live',
        base_url='https://api.playlogix.test',
        api_key='plx-secret',
        http_opener=live_easy_opener,
    )
    created_easy = easy_client.create_assessment(
        candidate_id='app-1',
        candidate_name='Ada',
        candidate_email='ada@example.com',
        difficulty_level='easy',
    )
    assert created_easy['provider_assessment_id'] == 'plx-easy-1'
    import json
    assert json.loads(captured_live[0].data.decode('utf-8'))['difficulty_level'] == 'easy'

    def pydantic_422_opener(request, timeout=15):
        raise urllib.error.HTTPError(
            request.full_url,
            422,
            'Unprocessable Entity',
            {},
            io.BytesIO(b'{"detail":[{"loc":["body","difficulty_level"],"msg":"Input should be medium or hard"}]}'),
        )

    pydantic_client = PlaylogixClient(
        mode='live',
        base_url='https://api.playlogix.test',
        api_key='plx-secret',
        http_opener=pydantic_422_opener,
    )
    with pytest.raises(PlaylogixError, match='Input should be medium or hard'):
        pydantic_client.create_assessment(
            candidate_id='app-1',
            candidate_name='Ada',
            candidate_email='ada@example.com',
            difficulty_level='medium',
        )



