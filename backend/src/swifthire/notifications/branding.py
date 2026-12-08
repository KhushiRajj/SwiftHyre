from __future__ import annotations

import html as html_lib
import inspect
from typing import Any
from urllib.parse import urlsplit

from flask import current_app, has_app_context

from .base import EmailSender, SendResult

def _public_logo_url() -> str | None:
    if not has_app_context():
        return None
    base_url = str(current_app.config.get('FRONTEND_BASE_URL') or '').strip().rstrip('/')
    parsed = urlsplit(base_url)
    if parsed.scheme not in {'http', 'https'} or parsed.hostname in {'localhost', '127.0.0.1', '::1'}:
        return None
    return f'{base_url}/swifthire-logo.png'


def send_email_with_branding(
    sender: EmailSender | Any,
    to: str,
    subject: str,
    text: str,
    idempotency_key: str,
    *,
    html: str | None = None,
    inline_images: dict[str, bytes] | None = None,
) -> SendResult:
    """Invoke sender.send with html/inline_images only when supported by the sender."""
    try:
        params = inspect.signature(sender.send).parameters
        accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        if html and (accepts_kwargs or 'html' in params):
            kwargs: dict[str, Any] = {'html': html}
            if inline_images and (accepts_kwargs or 'inline_images' in params):
                kwargs['inline_images'] = inline_images
            return sender.send(to, subject, text, idempotency_key, **kwargs)
    except (TypeError, ValueError):
        pass
    return sender.send(to, subject, text, idempotency_key)


def send_branded_email(
    sender: EmailSender | Any,
    to: str,
    subject: str,
    idempotency_key: str,
    *,
    recipient_name: str,
    heading: str,
    paragraphs: list[str],
    company_name: str = 'SwiftHyre',
    category: str = 'Candidate update',
    action_label: str | None = None,
    action_url: str | None = None,
    details: list[tuple[str, str]] | None = None,
    footer: str = 'This message was sent through SwiftHyre. Please contact the hiring team if you have questions.',
) -> SendResult:
    """Send a responsive, email-client-safe SwiftHyre HTML email and text fallback."""
    esc = html_lib.escape
    company = company_name.strip() or 'SwiftHyre'
    logo_url = _public_logo_url()
    logo_html = (
        f'<img src="{esc(logo_url, quote=True)}" width="38" height="38" alt="SwiftHyre" '
        'style="display:block;border:0;border-radius:9px;" />'
        if logo_url else
        '<span style="display:inline-block;width:38px;height:38px;line-height:38px;text-align:center;'
        'border-radius:9px;background:#176b52;color:#fff;font-size:20px;font-weight:700;">S</span>'
    )
    text_parts = [f'Dear {recipient_name},', '', heading, '', *paragraphs]
    if details:
        text_parts.extend(['', 'Details:', *(f'{label}: {value}' for label, value in details)])
    if action_label and action_url:
        text_parts.extend(['', f'{action_label}: {action_url}'])
    text_parts.extend(['', footer, '', f'{company} Recruiting Team'])
    details_html = ''
    if details:
        detail_rows = ''.join(
            f'<tr><td style="padding:8px 12px;border-bottom:1px solid #e6ece7;color:#65736a;font-size:13px;">{esc(label)}</td>'
            f'<td style="padding:8px 12px;border-bottom:1px solid #e6ece7;color:#24342b;font-size:13px;font-weight:600;text-align:right;">{esc(value)}</td></tr>'
            for label, value in details
        )
        details_html = f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:20px 0;background:#f7f9f7;border:1px solid #e3e9e4;border-radius:9px;">{detail_rows}</table>'
    action_html = ''
    if action_label and action_url:
        action_html = (
            f'<p style="margin:24px 0;"><a href="{esc(action_url, quote=True)}" '
            f'style="display:inline-block;padding:13px 21px;border-radius:8px;background:#176b52;color:#fff;'
            f'text-decoration:none;font-size:14px;font-weight:650;">{esc(action_label)}</a></p>'
            f'<p style="margin:0 0 20px;color:#66746b;font-size:12px;line-height:1.6;word-break:break-all;">'
            f'If the button does not work, copy this link into your browser:<br />'
            f'<a href="{esc(action_url, quote=True)}" style="color:#176b52;">{esc(action_url)}</a></p>'
        )
    paragraphs_html = ''.join(
        f'<p style="margin:0 0 14px;color:#435149;font-size:14px;line-height:1.7;">{esc(paragraph)}</p>'
        for paragraph in paragraphs
    )
    html_body = f'''<!doctype html>
<html lang="en"><body style="margin:0;padding:28px 12px;background:#f2f5f2;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#18211d;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;margin:0 auto;background:#fff;border:1px solid #e1e8e2;border-radius:12px;overflow:hidden;">
<tr><td style="padding:20px 26px;background:#14251f;"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr>
<td width="50" style="vertical-align:middle;">{logo_html}</td><td style="vertical-align:middle;"><strong style="display:block;color:#fff;font-size:17px;letter-spacing:-.02em;">SwiftHyre</strong><span style="color:#b5d8c2;font-size:12px;">{esc(company)} hiring process</span></td>
<td align="right" style="vertical-align:middle;"><span style="display:inline-block;padding:6px 9px;border-radius:99px;background:#244638;color:#c6e7d0;font-size:10px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;">{esc(category)}</span></td>
</tr></table></td></tr>
<tr><td style="padding:30px 26px 26px;"><p style="margin:0 0 8px;color:#54836a;font-size:11px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;">{esc(category)}</p>
<h1 style="margin:0 0 18px;color:#1b2b22;font-size:24px;line-height:1.3;letter-spacing:-.03em;">{esc(heading)}</h1>
<p style="margin:0 0 14px;color:#29372f;font-size:14px;line-height:1.6;">Dear <strong>{esc(recipient_name)},</strong></p>{paragraphs_html}{details_html}{action_html}
<p style="margin:24px 0 0;color:#66746b;font-size:12px;line-height:1.6;">{esc(footer)}</p>
<p style="margin:16px 0 0;color:#29372f;font-size:13px;line-height:1.6;">Kind regards,<br /><strong>{esc(company)} Recruiting Team</strong></p>
</td></tr><tr><td style="padding:14px 26px;border-top:1px solid #edf0ed;background:#fafbfa;color:#7a857d;font-size:11px;line-height:1.5;">SwiftHyre &middot; Hiring, thoughtfully organized.</td></tr>
</table></body></html>'''
    return send_email_with_branding(
        sender, to, subject, '\n'.join(text_parts), idempotency_key,
        html=html_body,
    )


def build_coding_assessment_email(
    *,
    candidate_name: str,
    job_title: str,
    company_name: str,
    round_number: int,
    assessment_link: str,
    difficulty_level: str,
    dsa_count: int,
    aptitude: bool,
) -> tuple[str, str, str, dict[str, bytes]]:
    round_label = f'Coding Assessment {round_number}'
    subject_round = f'Coding assessment {round_number}'
    company = company_name.strip() if company_name else 'SwiftHyre'
    difficulty_text = (difficulty_level or 'medium').strip().title()
    aptitude_text = 'Included' if aptitude else 'Not included'

    subject = f'{subject_round} invitation for {job_title} | SwiftHyre'
    text = (
        f'Hi {candidate_name},\n\n'
        f'You have been invited to complete {round_label} for {job_title} at {company} via SwiftHyre.\n\n'
        f'Assessment details:\n'
        f'- Round: {round_label}\n'
        f'- Difficulty: {difficulty_text}\n'
        f'- DSA Problems: {dsa_count}\n'
        f'- Aptitude Section: {aptitude_text}\n\n'
        f'Start your assessment here:\n{assessment_link}\n\n'
        f'Best regards,\nSwiftHyre Recruiting Team'
    )

    logo_url = _public_logo_url()
    logo_html = (
        f'<img src="{html_lib.escape(logo_url, quote=True)}" width="38" height="38" alt="SwiftHyre" '
        'style="display:block;border-radius:10px;border:0;" />'
        if logo_url
        else '<span style="display:inline-block;width:36px;height:36px;line-height:36px;text-align:center;'
             'border-radius:10px;background:#176b52;color:#ffffff;font-weight:700;font-size:18px;">S</span>'
    )

    esc = html_lib.escape
    html_body = f"""<!doctype html>
<html lang="en">
<body style="margin:0;padding:24px 12px;background:#f4f6f3;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#18211d;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:580px;margin:0 auto;background:#ffffff;border:1px solid #e3e9e4;border-radius:14px;overflow:hidden;">
    <tr>
      <td style="padding:20px 24px;background:#14251f;color:#f4f1e8;">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
          <tr>
            <td style="width:48px;vertical-align:middle;">{logo_html}</td>
            <td style="vertical-align:middle;">
              <div style="font-size:18px;font-weight:700;letter-spacing:-0.02em;color:#ffffff;">SwiftHyre</div>
              <div style="font-size:12px;color:#a6d7ad;">{esc(company)} &middot; Hiring Platform</div>
            </td>
            <td style="text-align:right;vertical-align:middle;">
              <span style="display:inline-block;padding:5px 10px;border-radius:999px;background:#244638;color:#b8e2c9;font-size:11px;font-weight:700;letter-spacing:0.04em;text-transform:uppercase;">{esc(round_label)}</span>
            </td>
          </tr>
        </table>
      </td>
    </tr>
    <tr>
      <td style="padding:26px 24px 20px;">
        <p style="margin:0 0 12px;font-size:15px;line-height:1.5;">Hi <strong>{esc(candidate_name)}</strong>,</p>
        <p style="margin:0 0 18px;font-size:14px;line-height:1.6;color:#44524a;">
          You have been invited to complete <strong>{esc(round_label)}</strong> for <strong>{esc(job_title)}</strong> at <strong>{esc(company)}</strong>.
        </p>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 0 22px;background:#f7f9f7;border:1px solid #e3e9e4;border-radius:10px;">
          <tr>
            <td style="padding:14px 16px;font-size:13px;line-height:1.65;color:#29372f;">
              <div><strong>Round:</strong> {esc(round_label)}</div>
              <div><strong>Difficulty:</strong> {esc(difficulty_text)}</div>
              <div><strong>DSA Problems:</strong> {dsa_count}</div>
              <div><strong>Aptitude Section:</strong> {esc(aptitude_text)}</div>
            </td>
          </tr>
        </table>
        <p style="margin:0 0 22px;">
          <a href="{esc(assessment_link, quote=True)}" style="display:inline-block;padding:12px 22px;border-radius:9px;background:#176b52;color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;">
            Start {esc(round_label)}
          </a>
        </p>
        <p style="margin:0;font-size:12px;line-height:1.6;color:#6f7b74;word-break:break-all;">
          Or open this link in your browser:<br />
          <a href="{esc(assessment_link, quote=True)}" style="color:#176b52;">{esc(assessment_link)}</a>
        </p>
      </td>
    </tr>
    <tr>
      <td style="padding:14px 24px;border-top:1px solid #edf0ed;background:#fbfcfb;font-size:12px;color:#6f7b74;">
        Sent via SwiftHyre Hiring Platform
      </td>
    </tr>
  </table>
</body>
</html>"""
    return subject, text, html_body, {}
