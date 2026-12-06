from __future__ import annotations

import html as html_lib
import inspect
from pathlib import Path
from typing import Any

from .base import EmailSender, SendResult

_LOGO_PATH = Path(__file__).resolve().parent / 'assets' / 'swifthire-logo.png'


def load_swifthire_logo_png() -> bytes | None:
    try:
        return _LOGO_PATH.read_bytes()
    except OSError:
        return None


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

    logo_bytes = load_swifthire_logo_png()
    inline_images: dict[str, bytes] = {'swifthire-logo': logo_bytes} if logo_bytes else {}
    logo_html = (
        '<img src="cid:swifthire-logo" width="38" height="38" alt="SwiftHyre" '
        'style="display:block;border-radius:10px;border:0;" />'
        if logo_bytes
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
    return subject, text, html_body, inline_images
