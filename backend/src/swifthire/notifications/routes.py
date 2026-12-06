from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request


dev_mail_bp = Blueprint('dev_mail', __name__, url_prefix='/api/dev')


@dev_mail_bp.get('/email-outbox')
def email_outbox():
    if not current_app.config.get('EMAIL_TEST_MODE') or request.remote_addr not in {'127.0.0.1', '::1'}:
        return jsonify({'error': 'not found'}), 404
    sender = current_app.extensions.get('email_sender')
    if not hasattr(sender, 'get_messages'):
        return jsonify({'error': 'email test mode is not active'}), 404
    return jsonify(sender.get_messages())
