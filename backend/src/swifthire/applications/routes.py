from __future__ import annotations

from datetime import date
from io import BytesIO

from flask import Blueprint, jsonify, request, send_file, session

from ..auth.service import get_recruiter_service
from ..jobs.service import get_job_service
from ..storage.base import StorageError
from .documents import get_applicant_document_service
from .service import get_application_service

applications_bp = Blueprint('applications', __name__, url_prefix='/api')


@applications_bp.get('/public/jobs/<slug>/applications')
def list_public_applications(slug: str):
    return jsonify({'error': 'job not found'}), 404


@applications_bp.post('/public/jobs/<slug>/applications')
def submit_public_application(slug: str):
    applicant_id = session.get('applicant_id')
    if not applicant_id or session.get('role') != 'applicant' or not session.get('email_verified'):
        return jsonify({'error': 'Sign in with a verified applicant account to apply.'}), 401
    applicant = get_recruiter_service().get_by_id(applicant_id)
    if applicant is None or applicant.role != 'applicant' or not applicant.email_verified:
        session.clear()
        return jsonify({'error': 'Sign in with a verified applicant account to apply.'}), 401
    job_service = get_job_service()
    job = job_service.get_by_slug(slug)
    if job is None or job.status != 'published':
        return jsonify({'error': 'job not found'}), 404
    if job.application_deadline and job.application_deadline < date.today().isoformat():
        return jsonify({'error': 'The application deadline for this role has passed.'}), 410

    name = applicant.name
    email = applicant.email
    uploaded_file = request.files.get('cv')
    document_id = request.form.get('document_id', '').strip()
    if uploaded_file is not None and uploaded_file.filename:
        file_bytes = uploaded_file.read()
        file_name = uploaded_file.filename
        content_type = (uploaded_file.mimetype or 'application/pdf').lower()
        is_pdf = file_name.lower().endswith('.pdf') or content_type == 'application/pdf'
        if not file_bytes or not is_pdf or len(file_bytes) > 10 * 1024 * 1024:
            return jsonify({'error': 'Please upload a PDF file under 10 MiB.'}), 400
    elif document_id:
        document_service = get_applicant_document_service()
        document = document_service.get_for_applicant(document_id, applicant_id)
        if document is None:
            return jsonify({'error': 'Select one of your saved PDF documents.'}), 400
        file_bytes = document_service.read(document)
        file_name = document.filename
        content_type = 'application/pdf'
        if not file_bytes:
            return jsonify({'error': 'The saved document could not be read. Upload it again.'}), 400
    else:
        return jsonify({'error': 'Upload a PDF or select a saved document.'}), 400

    service = get_application_service()
    if any(item.job_id == job.id for item in service.list_for_applicant(applicant_id)):
        return jsonify({'error': 'you have already applied for this role'}), 409
    try:
        application = service.submit_application(job, name, email, BytesIO(file_bytes), content_type, applicant_id)
    except (StorageError, ValueError) as exc:
        return jsonify({'error': str(exc)}), 400

    response = jsonify({
        'id': application.id,
        'job_id': application.job_id,
        'applicant_name': application.applicant_name,
        'email': application.email,
        'cv': application.cv.to_dict(),
        'status': application.status,
        'created_at': application.created_at,
    })
    response.status_code = 201
    return response


def _verified_applicant_id():
    applicant_id = session.get('applicant_id')
    if not applicant_id or session.get('role') != 'applicant' or not session.get('email_verified'):
        return None
    applicant = get_recruiter_service().get_by_id(applicant_id)
    if applicant is None or applicant.role != 'applicant' or not applicant.email_verified:
        session.clear()
        return None
    return applicant_id


@applications_bp.get('/applicant/documents')
def list_my_documents():
    applicant_id = _verified_applicant_id()
    if applicant_id is None:
        return jsonify({'error': 'verified applicant account required'}), 401
    documents = get_applicant_document_service().list_for_applicant(applicant_id)
    return jsonify([item.to_dict() for item in documents])


@applications_bp.post('/applicant/documents')
def upload_my_document():
    applicant_id = _verified_applicant_id()
    if applicant_id is None:
        return jsonify({'error': 'verified applicant account required'}), 401
    uploaded_file = request.files.get('document')
    if uploaded_file is None or not uploaded_file.filename:
        return jsonify({'error': 'Choose a PDF document to upload.'}), 400
    file_bytes = uploaded_file.read()
    content_type = (uploaded_file.mimetype or 'application/pdf').lower()
    if not file_bytes or len(file_bytes) > 10 * 1024 * 1024 or not (uploaded_file.filename.lower().endswith('.pdf') or content_type == 'application/pdf'):
        return jsonify({'error': 'Please upload a PDF file under 10 MiB.'}), 400
    try:
        document = get_applicant_document_service().add(applicant_id, uploaded_file.filename, BytesIO(file_bytes), content_type)
    except StorageError as exc:
        return jsonify({'error': str(exc)}), 400
    return jsonify(document.to_dict()), 201


@applications_bp.get('/applicant/documents/<document_id>/download')
def download_my_document(document_id: str):
    applicant_id = _verified_applicant_id()
    if applicant_id is None:
        return jsonify({'error': 'verified applicant account required'}), 401
    service = get_applicant_document_service()
    document = service.get_for_applicant(document_id, applicant_id)
    contents = service.read(document) if document else None
    if document is None or contents is None:
        return jsonify({'error': 'document not found'}), 404
    return send_file(BytesIO(contents), mimetype='application/pdf', as_attachment=True, download_name=document.filename)


@applications_bp.delete('/applicant/documents/<document_id>')
def delete_my_document(document_id: str):
    applicant_id = _verified_applicant_id()
    if applicant_id is None:
        return jsonify({'error': 'verified applicant account required'}), 401
    service = get_applicant_document_service()
    document = service.get_for_applicant(document_id, applicant_id)
    if document is None:
        return jsonify({'error': 'document not found'}), 404
    service.delete(document)
    return jsonify({'deleted': True})


@applications_bp.get('/applicant/applications')
def list_my_applications():
    applicant_id = session.get('applicant_id')
    if not applicant_id or session.get('role') != 'applicant' or not session.get('email_verified'):
        return jsonify({'error': 'verified applicant account required'}), 401
    applications = get_application_service().list_for_applicant(applicant_id)
    jobs = get_job_service()
    return jsonify([{
        'id': item.id,
        'job_id': item.job_id,
        'public_slug': jobs.get_by_id(item.job_id).public_slug if jobs.get_by_id(item.job_id) else '',
        'job_title': jobs.get_by_id(item.job_id).title if jobs.get_by_id(item.job_id) else 'Role no longer available',
        'company_name': jobs.get_by_id(item.job_id).company_name if jobs.get_by_id(item.job_id) else '',
        'status': item.status,
        'current_stage': item.current_stage,
        'screening_score': (item.screening_result or {}).get('score'),
        'screening_status': (item.screening_result or {}).get('status', 'pending'),
        'screening_eligible': (item.screening_result or {}).get('eligible'),
        'screening_threshold': (item.screening_result or {}).get('threshold', 75),
        'created_at': item.created_at,
    } for item in applications])
