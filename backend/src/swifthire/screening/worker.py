from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime, timezone

from ..ai.cloud_provider import CloudModelProvider
from ..applications.service import get_application_service
from ..jobs.service import get_job_service
from .matcher import ResumeMatcher
from .queue import ScreeningQueue
from ..jobs.models import CV_SCREENING_THRESHOLD

LOGGER = logging.getLogger(__name__)


def process_one(app) -> bool:
    from .. import clear_cached_services

    with app.app_context():
        queue: ScreeningQueue = app.extensions['screening_queue']
        item = queue.claim_next()
        if item is None:
            return False
        clear_cached_services(app)
        applications = get_application_service()
        application = applications.get_by_id(item['application_id'])
        job = get_job_service().get_by_id(item['job_id'])
        if application is None or job is None or application.job_id != job.id:
            queue.fail(
                item['id'],
                'Job or application no longer exists.',
                result={
                    'status': 'screening_failed', 'score': None, 'eligible': False,
                    'criteria': [], 'summary': 'Job or application no longer exists.', 'method': 'unavailable',
                },
            )
            return True
        provider = CloudModelProvider(
            endpoint=app.config.get('SWIFTHYRE_MODEL_ENDPOINT'),
            api_key=app.config.get('SWIFTHYRE_MODEL_API_KEY'),
            model=app.config.get('SWIFTHYRE_MODEL_NAME'),
        )
        if not provider.configured:
            queue.fail(item['id'], 'Model provider is not configured.', result={'status': 'screening_failed', 'score': None, 'eligible': False, 'criteria': [], 'summary': 'Model provider is not configured.', 'method': 'unavailable'})
            return True
        try:
            result = ResumeMatcher(provider=provider).match(f'{job.title}\n\n{job.description}', application.resume_extracted_text or '')
            score = result.score
            result_payload = {
                'status': result.status, 'score': score,
                'eligible': result.status == 'ok' and score is not None and score >= CV_SCREENING_THRESHOLD,
                'criteria': [criterion.__dict__ for criterion in result.criteria], 'summary': result.summary,
                'method': 'model' if result.status == 'ok' else 'unavailable', 'threshold': CV_SCREENING_THRESHOLD,
                'screened_at': datetime.now(timezone.utc).isoformat(),
            }
            if result.status == 'ok':
                LOGGER.info('Screening completed job_id=%s application_id=%s score=%s', job.id, application.id, score)
                queue.finish(item['id'], result_payload)
            else:
                LOGGER.warning('Screening failed job_id=%s application_id=%s summary=%s', job.id, application.id, result.summary)
                queue.fail(item['id'], result.summary or 'Model could not score this CV.', result=result_payload)
        except (RuntimeError, ValueError, OSError) as exc:
            LOGGER.warning('Screening exception job_id=%s application_id=%s error=%s', job.id, application.id, exc)
            failure = {'status': 'screening_failed', 'score': None, 'eligible': False, 'criteria': [], 'summary': 'Screening failed and can be retried.', 'method': 'unavailable', 'error': str(exc)[:500]}
            queue.fail(item['id'], str(exc), result=failure)
        return True


def main() -> None:
    from .. import create_app

    parser = argparse.ArgumentParser(description='Process queued SwiftHyre CV screening jobs.')
    parser.add_argument('--once', action='store_true', help='Process at most one queued application.')
    parser.add_argument('--poll-seconds', type=float, default=2.0)
    args = parser.parse_args()
    app = create_app()
    LOGGER.info('Screening worker started; polling every %.1fs', max(0.2, args.poll_seconds))
    try:
        while True:
            worked = process_one(app)
            if args.once:
                break
            if not worked:
                time.sleep(max(0.2, args.poll_seconds))
    except KeyboardInterrupt:
        pass
    finally:
        app.extensions['screening_queue'].close()
        app.extensions['state_store'].close()


if __name__ == '__main__':
    main()
