from __future__ import annotations

import json
import logging
import math
import re
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request

LOGGER = logging.getLogger(__name__)

_VALID_MODES = {'mock', 'live'}
_VALID_FORMATS = {'json', 'soap'}
_UNSAFE_XML_MARKERS = ('<!doctype', '<!entity')
_KNOWN_RESULT_TAGS = {
    'assessmentid',
    'providerassessmentid',
    'candidateid',
    'score',
    'totalscore',
    'percentage',
    'summary',
    'feedback',
    'status',
}


class PlaylogixError(Exception):
    """Raised when Playlogix configuration, transport, or payload validation fails."""


def _local_tag(tag: str) -> str:
    return tag.split('}', 1)[-1]


def _to_snake_case(name: str) -> str:
    step1 = re.sub(r'(.)([A-Z][a-z]+)', r'\1_\2', name)
    return re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', step1).lower()


def _optional_str(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _validate_score(value: Any, *, allow_str: bool = False) -> int:
    if isinstance(value, bool):
        raise PlaylogixError('Playlogix score must be an integer between 0 and 100.')
    if isinstance(value, int):
        score = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise PlaylogixError('Playlogix score must be a finite number between 0 and 100.')
        score = round(value)
    elif allow_str and isinstance(value, str):
        text = value.strip()
        if not re.fullmatch(r'-?\d+(?:\.\d+)?', text):
            raise PlaylogixError('Playlogix score must be a number between 0 and 100.')
        parsed = float(text) if '.' in text else int(text)
        if isinstance(parsed, float) and not math.isfinite(parsed):
            raise PlaylogixError('Playlogix score must be a finite number between 0 and 100.')
        score = round(parsed)
    else:
        raise PlaylogixError('Playlogix score must be an integer between 0 and 100.')

    if not (0 <= score <= 100):
        raise PlaylogixError('Playlogix score must be between 0 and 100.')
    return score


def _reject_unsafe_xml(text: str) -> None:
    lowered = text.lower()
    if any(marker in lowered for marker in _UNSAFE_XML_MARKERS):
        raise PlaylogixError('Unsafe XML payload containing DOCTYPE or ENTITY declarations is rejected.')


def _extract_xml_leaves(root: ET.Element) -> dict[str, tuple[str, str]]:
    leaves: dict[str, tuple[str, str]] = {}
    for elem in root.iter():
        local = _local_tag(elem.tag)
        lower = local.lower()
        if lower == 'fault':
            raise PlaylogixError('Playlogix SOAP response returned a Fault.')
        if len(elem) == 0 and elem.text is not None:
            text = elem.text.strip()
            if text:
                leaves[lower] = (local, text)
    return leaves


def _decode_body(raw_body: str | bytes) -> str:
    if isinstance(raw_body, bytes):
        try:
            text = raw_body.decode('utf-8')
        except UnicodeDecodeError as exc:
            raise PlaylogixError('Playlogix payload is not valid UTF-8.') from exc
    elif isinstance(raw_body, str):
        text = raw_body
    else:
        raise PlaylogixError('Playlogix payload must be str or bytes.')

    stripped = text.strip()
    if not stripped:
        raise PlaylogixError('Playlogix payload is empty.')
    return stripped


class PlaylogixClient:
    """Adapter for creating Playlogix coding assessments and retrieving/parsing results."""

    def __init__(
        self,
        mode: str = 'mock',
        base_url: str = '',
        api_key: str = '',
        response_format: str = 'json',
        callback_url: str = '',
        http_opener: Callable[..., Any] | None = None,
    ) -> None:
        normalized_mode = (mode or 'mock').strip().lower()
        if normalized_mode not in _VALID_MODES:
            raise PlaylogixError(f'Unsupported Playlogix mode: {mode}')

        normalized_format = (response_format or 'json').strip().lower()
        if normalized_format not in _VALID_FORMATS:
            raise PlaylogixError(f'Unsupported Playlogix response format: {response_format}')

        self.mode = normalized_mode
        self.base_url = (base_url or '').strip().rstrip('/')
        self.api_key = (api_key or '').strip()
        self.response_format = normalized_format
        self.callback_url = (callback_url or '').strip()
        self._http_opener = http_opener or urllib.request.urlopen

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> PlaylogixClient:
        return cls(
            mode=str(config.get('PLAYLOGIX_MODE') or 'mock'),
            base_url=str(config.get('PLAYLOGIX_BASE_URL') or ''),
            api_key=str(config.get('PLAYLOGIX_API_KEY') or ''),
            response_format=str(config.get('PLAYLOGIX_FORMAT') or 'json'),
            callback_url=str(config.get('PLAYLOGIX_CALLBACK_URL') or ''),
        )

    def create_assessment(
        self,
        candidate_id: str,
        candidate_name: str,
        difficulty_level: str,
        dsa_count: int = 2,
        aptitude: bool = True,
        candidate_email: str = '',
        callback_url: str = '',
    ) -> dict[str, Any]:
        if not candidate_id or not str(candidate_id).strip():
            raise PlaylogixError('candidate_id is required.')

        if self.mode == 'mock':
            assessment_id = f'plx-{uuid.uuid4().hex[:12]}'
            return {
                'provider_assessment_id': assessment_id,
                'assessment_link': f'https://playlogix.mock/assessment/{assessment_id}',
                'raw_format': self.response_format,
            }

        self._require_live_config()
        resolved_email = (candidate_email or '').strip()
        if not resolved_email:
            raise PlaylogixError('candidate_email is required for Playlogix live mode.')
        normalized_diff = (difficulty_level or '').strip().lower()
        if normalized_diff not in {'easy', 'medium', 'hard'}:
            raise PlaylogixError("difficulty_level must be 'easy', 'medium', or 'hard'.")
        body: dict[str, Any] = {
            'candidate_id': candidate_id,
            'candidate_name': candidate_name,
            'candidate_email': resolved_email,
            'difficulty_level': normalized_diff,
            'dsa_count': dsa_count,
            'aptitude': aptitude,
        }
        resolved_callback = (callback_url or self.callback_url or '').strip()
        if resolved_callback:
            body['callback_url'] = resolved_callback
        payload = json.dumps(body).encode('utf-8')
        accept_header = 'text/xml, application/xml' if self.response_format == 'soap' else 'application/json'
        request = Request(
            f'{self.base_url}/assessments',
            data=payload,
            headers={
                'Authorization': f'Bearer {self.api_key}',
                'Content-Type': 'application/json',
                'Accept': accept_header,
                'User-Agent': 'SwiftHyre/1.0',
            },
            method='POST',
        )
        raw_body, content_type = self._perform_request(request)
        return self._parse_create_response(raw_body, content_type)

    def fetch_results(self, provider_assessment_id: str, mock_score: int | None = None) -> dict[str, Any]:
        assessment_id = (provider_assessment_id or '').strip()
        if not assessment_id:
            raise PlaylogixError('provider_assessment_id is required.')

        if self.mode == 'mock':
            score = 80 if mock_score is None else _validate_score(mock_score)
            return {
                'status': 'completed',
                'score': score,
                'summary': f'Mock Playlogix assessment completed with score {score}/100.',
                'details': {
                    'provider_assessment_id': assessment_id,
                    'dsa_score': score,
                    'aptitude_score': score,
                    'mode': 'mock',
                },
                'raw_format': self.response_format,
            }

        self._require_live_config()
        encoded_id = urllib.parse.quote(assessment_id, safe='')
        accept_header = 'text/xml, application/xml' if self.response_format == 'soap' else 'application/json'
        request = Request(
            f'{self.base_url}/assessments/{encoded_id}/results',
            headers={
                'Authorization': f'Bearer {self.api_key}',
                'Accept': accept_header,
                'User-Agent': 'SwiftHyre/1.0',
            },
            method='GET',
        )
        raw_body, content_type = self._perform_request(request)
        parsed = self.parse_result_payload(raw_body, content_type=content_type)
        return {
            'status': parsed.get('status', 'completed'),
            'score': parsed['score'],
            'summary': parsed['summary'],
            'details': parsed['details'],
            'raw_format': parsed['raw_format'],
        }

    def parse_result_payload(self, raw_body: str | bytes, content_type: str = '') -> dict[str, Any]:
        text = _decode_body(raw_body)
        fmt = self._detect_payload_format(text, content_type)
        if fmt == 'soap':
            return self._parse_soap_result(text)
        return self._parse_json_result(text)

    def _require_live_config(self) -> None:
        if not self.base_url or not self.api_key:
            raise PlaylogixError('Playlogix live mode requires PLAYLOGIX_BASE_URL and PLAYLOGIX_API_KEY.')

    def _perform_request(self, request: Request) -> tuple[bytes, str]:
        try:
            response = self._http_opener(request, timeout=30)
            if hasattr(response, '__enter__'):
                with response as handle:
                    raw = handle.read()
                    headers = getattr(handle, 'headers', None)
            else:
                raw = response.read()
                headers = getattr(response, 'headers', None)
        except HTTPError as exc:
            detail = ''
            try:
                raw_err = exc.read()
                if raw_err:
                    err_json = json.loads(raw_err.decode('utf-8', errors='replace'))
                    if isinstance(err_json, dict):
                        raw_detail = err_json.get('detail')
                        if isinstance(raw_detail, str):
                            detail = raw_detail.strip()[:300]
                        elif isinstance(raw_detail, list) and raw_detail:
                            msgs = [str(item.get('msg', '')).strip() for item in raw_detail if isinstance(item, dict) and item.get('msg')]
                            if msgs:
                                detail = '; '.join(msgs)[:300]
            except Exception:
                detail = ''
            suffix = f': {detail}' if detail else '.'
            LOGGER.warning('Playlogix request failed with HTTP %s%s', exc.code, suffix)
            raise PlaylogixError(f'Playlogix provider returned HTTP {exc.code}{suffix}') from exc
        except (URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, 'reason', exc)
            LOGGER.warning('Playlogix request failed: %s (%s)', type(exc).__name__, reason)
            if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError) or 'timed out' in str(reason).lower():
                raise PlaylogixError('Playlogix provider timed out. Please try again.') from exc
            raise PlaylogixError('Playlogix provider request failed.') from exc

        content_type = headers.get('Content-Type', '') if headers is not None else ''
        if isinstance(raw, str):
            raw = raw.encode('utf-8')
        return raw, str(content_type or '')

    def _detect_payload_format(self, text: str, content_type: str) -> str:
        ct = (content_type or '').lower()
        if 'xml' in ct or 'soap' in ct:
            return 'soap'
        if 'json' in ct:
            return 'json'
        if text.startswith('<'):
            return 'soap'
        if text.startswith('{') or text.startswith('['):
            return 'json'
        raise PlaylogixError('Unsupported Playlogix payload format.')

    def _parse_create_response(self, raw_body: bytes, content_type: str) -> dict[str, Any]:
        text = _decode_body(raw_body)
        fmt = self._detect_payload_format(text, content_type)
        if fmt == 'soap':
            _reject_unsafe_xml(text)
            try:
                root = ET.fromstring(text)
            except ET.ParseError as exc:
                raise PlaylogixError('Invalid Playlogix SOAP XML response.') from exc
            leaves = _extract_xml_leaves(root)
            assessment_id = _optional_str(
                (leaves.get('providerassessmentid') or leaves.get('assessmentid') or leaves.get('id') or (None, None))[1]
            )
            assessment_link = _optional_str(
                (leaves.get('assessmentlink') or leaves.get('link') or leaves.get('url') or (None, None))[1]
            )
        else:
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise PlaylogixError('Invalid Playlogix JSON response.') from exc
            if not isinstance(data, dict):
                raise PlaylogixError('Playlogix JSON response must be an object.')
            assessment_id = _optional_str(
                data.get('provider_assessment_id') or data.get('assessment_id') or data.get('id')
            )
            assessment_link = _optional_str(
                data.get('assessment_link') or data.get('link') or data.get('url')
            )

        if not assessment_id or not assessment_link:
            raise PlaylogixError('Playlogix create response missing assessment identifier or link.')

        return {
            'provider_assessment_id': assessment_id,
            'assessment_link': assessment_link,
            'raw_format': fmt,
        }

    def _parse_json_result(self, text: str) -> dict[str, Any]:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise PlaylogixError('Invalid Playlogix JSON result payload.') from exc

        if not isinstance(data, dict):
            raise PlaylogixError('Playlogix JSON result payload must be an object.')
        raw_status = _optional_str(data.get('status'))
        normalized_status = raw_status.lower() if raw_status else None
        raw_score = next((data[key] for key in ('score', 'total_score', 'percentage') if key in data and data[key] is not None), None)
        provider_assessment_id = _optional_str(data.get('provider_assessment_id') or data.get('assessment_id'))
        candidate_id = _optional_str(data.get('candidate_id'))

        details: dict[str, Any] = {}
        if isinstance(data.get('details'), dict):
            details.update(data['details'])
        excluded = {'score', 'summary', 'provider_assessment_id', 'assessment_id', 'candidate_id', 'details'}
        for key, value in data.items():
            if key not in excluded:
                details[key] = value

        if raw_score is None:
            if normalized_status in {'pending', 'in_progress', 'cancelled'}:
                raw_summary = next(
                    (data.get(key) for key in ('summary', 'feedback') if isinstance(data.get(key), str) and data.get(key).strip()),
                    None,
                )
                summary = raw_summary.strip() if raw_summary else f'Playlogix assessment is {normalized_status.replace("_", " ")}.'
                return {
                    'status': normalized_status,
                    'score': None,
                    'summary': summary,
                    'details': details,
                    'raw_format': 'json',
                    'provider_assessment_id': provider_assessment_id,
                    'candidate_id': candidate_id,
                }
            raise PlaylogixError('Playlogix result payload missing score.')

        score = _validate_score(raw_score, allow_str=True)
        raw_summary = next(
            (data.get(key) for key in ('summary', 'feedback', 'status') if isinstance(data.get(key), str) and data.get(key).strip()),
            None,
        )
        summary = raw_summary.strip() if raw_summary else f'Playlogix score: {score}/100'

        return {
            'status': normalized_status or 'completed',
            'score': score,
            'summary': summary,
            'details': details,
            'raw_format': 'json',
            'provider_assessment_id': provider_assessment_id,
            'candidate_id': candidate_id,
        }

    def _parse_soap_result(self, text: str) -> dict[str, Any]:
        _reject_unsafe_xml(text)
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise PlaylogixError('Invalid Playlogix SOAP XML result payload.') from exc

        leaves_by_key = _extract_xml_leaves(root)

        score_entry = next((leaves_by_key[key][1] for key in ('score', 'totalscore', 'percentage') if key in leaves_by_key), None)
        if score_entry is None:
            raise PlaylogixError('Playlogix SOAP payload missing Score.')

        score = _validate_score(score_entry, allow_str=True)
        provider_assessment_id = _optional_str(
            (leaves_by_key.get('providerassessmentid') or leaves_by_key.get('assessmentid') or (None, None))[1]
        )
        candidate_id = _optional_str((leaves_by_key.get('candidateid') or (None, None))[1])
        summary_val = next(
            (
                leaves_by_key[key][1]
                for key in ('summary', 'feedback', 'status')
                if key in leaves_by_key and isinstance(leaves_by_key[key][1], str) and leaves_by_key[key][1].strip()
            ),
            None,
        )
        summary = summary_val.strip() if summary_val else f'Playlogix score: {score}/100'

        details: dict[str, Any] = {}
        for lower, (orig_tag, value) in leaves_by_key.items():
            if lower in _KNOWN_RESULT_TAGS:
                continue
            snake_key = _to_snake_case(orig_tag)
            details[snake_key] = int(value) if re.fullmatch(r'-?\d+', value) else value

        return {
            'score': score,
            'summary': summary,
            'details': details,
            'raw_format': 'soap',
            'provider_assessment_id': provider_assessment_id,
            'candidate_id': candidate_id,
        }
