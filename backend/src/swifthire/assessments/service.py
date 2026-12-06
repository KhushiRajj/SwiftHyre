from __future__ import annotations

import random
from threading import RLock
from typing import Any

from flask import current_app

from ..applications.service import get_application_service
from ..jobs.service import get_job_service
from .models import Assessment, AssessmentQuestion

QUESTION_BANK = [
    ('What is the primary goal of user research?', ['A', 'B', 'C', 'D'], 'A'),
    ('Which practice best reduces design churn?', ['A', 'B', 'C', 'D'], 'B'),
    ('What does a strong product brief include?', ['A', 'B', 'C', 'D'], 'C'),
    ('Which metric best tracks product adoption?', ['A', 'B', 'C', 'D'], 'D'),
    ('Which statement best describes a sprint review?', ['A', 'B', 'C', 'D'], 'A'),
    ('A well-scoped experiment should do what?', ['A', 'B', 'C', 'D'], 'B'),
    ('Which task is most aligned to a design lead role?', ['A', 'B', 'C', 'D'], 'C'),
    ('Which signal indicates strong stakeholder alignment?', ['A', 'B', 'C', 'D'], 'D'),
    ('What is the most useful outcome of usability testing?', ['A', 'B', 'C', 'D'], 'A'),
    ('Which artifact best supports prioritization?', ['A', 'B', 'C', 'D'], 'B'),
]


class AssessmentService:
    def __init__(self, state_store=None) -> None:
        self._state_store = state_store
        self._assessments_by_id: dict[str, Assessment] = {}
        self._assessments_by_token: dict[str, Assessment] = {}
        self._assessments_by_application: dict[str, list[Assessment]] = {}
        self._lock = RLock()
        for item in (state_store.load('assessments') if state_store else None) or []:
            item['questions'] = [AssessmentQuestion(**question) for question in item.get('questions', [])]
            assessment = Assessment(**item)
            self._assessments_by_id[assessment.id] = assessment
            self._assessments_by_token[assessment.token] = assessment
            self._assessments_by_application.setdefault(assessment.application_id, []).append(assessment)

    def create_assessment(self, application_id: str, job_id: str, stage: str) -> Assessment:
        with self._lock:
            assessment = Assessment.create(application_id, job_id, stage)
            self._assessments_by_id[assessment.id] = assessment
            self._assessments_by_token[assessment.token] = assessment
            self._assessments_by_application.setdefault(application_id, []).append(assessment)

            pool = list(QUESTION_BANK)
            random.Random(assessment.id).shuffle(pool)
            assessment.questions = [
                AssessmentQuestion(
                    id=f'q{index + 1}',
                    prompt=prompt,
                    choices=choices,
                    answer=correct,
                )
                for index, (prompt, choices, correct) in enumerate(pool[:10])
            ]
            self.save()
            return assessment

    def create_invitation(self, application_id: str, job_id: str, stage: str) -> Assessment:
        with self._lock:
            assessments = self._assessments_by_application.get(application_id, [])
            if any(
                assessment.stage == stage and assessment.status in {'pending_review', 'submitted'}
                for assessment in assessments
            ):
                raise ValueError('an active or completed assessment already exists')

            self.revoke_failed_invitations(application_id, stage)
            return self.create_assessment(application_id, job_id, stage)

    def revoke_failed_invitations(self, application_id: str, stage: str) -> None:
        with self._lock:
            for assessment in self.get_for_application(application_id):
                if assessment.stage == stage and assessment.status in {'failed', 'not_sent'}:
                    assessment.status = 'revoked'

    def get_by_token(self, token: str) -> Assessment | None:
        with self._lock:
            return self._assessments_by_token.get(token)

    def get_for_application(self, application_id: str) -> list[Assessment]:
        with self._lock:
            return list(self._assessments_by_application.get(application_id, []))

    def submit_answers(self, token: str, answers: dict[str, str]) -> Assessment:
        assessment = self.get_by_token(token)
        if assessment is None or assessment.used_token or assessment.status != 'pending_review':
            raise LookupError('assessment not found')

        if not isinstance(answers, dict):
            raise ValueError('answers must be an object')

        question_ids = {question.id for question in assessment.questions}
        if set(answers) != question_ids:
            raise ValueError('answers must include exactly one response for every question')
        if any(
            not isinstance(answer, str) or answer not in question.choices
            for question in assessment.questions
            for answer in [answers[question.id]]
        ):
            raise ValueError('answer is not a valid choice')

        total = 0
        for question in assessment.questions:
            if answers[question.id] == question.answer:
                total += 1
        score = int((total / max(len(assessment.questions), 1)) * 100)

        assessment.answers = dict(answers)
        assessment.score = score
        assessment.used_token = True
        assessment.status = 'submitted'
        self.save()
        return assessment

    def get_application_assessments(self, application_id: str) -> list[Assessment]:
        return self.get_for_application(application_id)

    def delete_for_job(self, job_id: str) -> None:
        with self._lock:
            to_remove = [item for item in self._assessments_by_id.values() if item.job_id == job_id]
            if not to_remove:
                return
            for item in to_remove:
                self._assessments_by_id.pop(item.id, None)
                self._assessments_by_token.pop(item.token, None)
                self._assessments_by_application.pop(item.application_id, None)
        self.save()

    def save(self) -> None:
        if self._state_store:
            with self._lock:
                self._state_store.save('assessments', [
                    {
                        **vars(assessment),
                        'questions': [vars(question) for question in assessment.questions],
                    }
                    for assessment in self._assessments_by_id.values()
                ])


def get_assessment_service() -> AssessmentService:
    service = current_app.extensions.get('assessment_service')
    if service is None:
        service = AssessmentService(current_app.extensions.get('state_store'))
        current_app.extensions['assessment_service'] = service
    return service
