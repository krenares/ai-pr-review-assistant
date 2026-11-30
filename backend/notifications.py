"""Render and deliver account notices. Links use the URL fragment so tokens never reach servers or logs."""

from __future__ import annotations

import logging

import email_service as templates
from auth_service import RESET_LIFETIME, VERIFY_LIFETIME, AuthService, Notice
from database import DatabaseError
from email_service import Delivery, Mailer, Message, public_app_url

logger = logging.getLogger(__name__)


def render(notice: Notice) -> Message:
    app = public_app_url()
    hours, minutes = int(VERIFY_LIFETIME.total_seconds() // 3600), int(RESET_LIFETIME.total_seconds() // 60)
    match notice.kind:
        case 'verify':
            return templates.verification(notice.to, notice.name, f'{app}/verify-email#token={notice.token}', hours)
        case 'email_change':
            return templates.email_change(notice.to, notice.name, f'{app}/verify-email#token={notice.token}', hours)
        case 'email_changed':
            return templates.email_changed(notice.to, notice.name, notice.detail or '')
        case 'already_registered':
            return templates.already_registered(notice.to, notice.name, f'{app}/login', f'{app}/forgot-password')
        case 'approved':
            return templates.approved(notice.to, notice.name, f'{app}/login')
        case 'rejected':
            return templates.rejected(notice.to, notice.name)
        case 'reset':
            return templates.password_reset(notice.to, notice.name, f'{app}/reset-password#token={notice.token}', minutes)
        case 'password_changed':
            return templates.password_changed(notice.to, notice.name)
    raise ValueError('Unknown notice kind.')


def deliver(notice: Notice | None, mailer: Mailer, auth: AuthService) -> Delivery:
    """Never raises. Records only the kind and outcome for the account's audit trail."""
    if notice is None:
        return 'skipped'
    try:
        outcome = mailer.send(render(notice))
    except ValueError:
        logger.warning('Notification not sent: PUBLIC_APP_URL is invalid.')
        outcome = 'failed'
    if notice.user_id is not None:
        try:
            auth.record_delivery(notice.user_id, notice.kind, outcome)
        except DatabaseError:
            pass
    return outcome
