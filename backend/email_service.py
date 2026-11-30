"""Transactional email: verification links and account notifications.

Delivery modes (EMAIL_DELIVERY):
- ``outbox`` (default, local development): each message is written as an ``.eml`` file readable
  only by the server's user (0600) in EMAIL_OUTBOX_DIR. Nothing leaves the machine and links
  are never printed to logs.
- ``smtp``: sent through the configured server with STARTTLS or implicit TLS and a timeout.
  Unencrypted SMTP is accepted only for a loopback relay.
- ``disabled``: nothing is delivered; callers report the notification as skipped.

``send`` never raises and never logs message bodies, links, tokens or credentials. Callers
record only whether delivery succeeded.
"""

from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid
import logging
import os
from pathlib import Path
import secrets
import smtplib
import ssl
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator

logger = logging.getLogger(__name__)
BACKEND_DIR = Path(__file__).resolve().parent
Delivery = Literal['sent', 'failed', 'skipped']
LOOPBACK = {'localhost', '127.0.0.1', '::1'}


def public_app_url() -> str:
    """Browser-facing origin used in links. Must be an http(s) origin without path or query."""
    value = os.environ.get('PUBLIC_APP_URL', 'http://127.0.0.1:5173').strip().rstrip('/')
    parts = urlsplit(value)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.path or parts.query or parts.fragment or parts.username:
        raise ValueError('PUBLIC_APP_URL must be an http(s) origin such as https://reviews.example.com.')
    if parts.scheme == 'http' and parts.hostname not in LOOPBACK:
        raise ValueError('PUBLIC_APP_URL must use https outside local development.')
    return value


class EmailSettings(BaseModel):
    delivery: Literal['outbox', 'smtp', 'disabled'] = 'outbox'
    sender: str = Field(default='PR Review Assistant <no-reply@localhost>', max_length=254)
    outbox_dir: Path = BACKEND_DIR / '.mail-outbox'
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal['starttls', 'tls', 'none'] = 'starttls'
    smtp_username: str | None = None
    smtp_password: SecretStr | None = Field(default=None, repr=False, exclude=True)
    timeout_seconds: float = Field(default=10, gt=0, le=30, allow_inf_nan=False)

    @field_validator('sender')
    @classmethod
    def single_line(cls, value: str) -> str:
        if any(ch in value for ch in '\r\n') or '@' not in value:
            raise ValueError('EMAIL_FROM must be one address, optionally with a display name.')
        return value.strip()

    @model_validator(mode='after')
    def smtp_requirements(self) -> 'EmailSettings':
        if self.delivery == 'smtp':
            if not self.smtp_host:
                raise ValueError('SMTP_HOST is required when EMAIL_DELIVERY=smtp.')
            if self.smtp_security == 'none' and self.smtp_host not in LOOPBACK:
                raise ValueError('Unencrypted SMTP is allowed only for a loopback relay.')
            if bool(self.smtp_username) != bool(self.smtp_password and self.smtp_password.get_secret_value()):
                raise ValueError('Set both SMTP_USERNAME and SMTP_PASSWORD, or neither.')
        return self

    @classmethod
    def from_environment(cls) -> 'EmailSettings':
        env = os.environ.get
        values: dict[str, object] = {
            'delivery': (env('EMAIL_DELIVERY') or 'outbox').strip().lower(),
            'smtp_security': (env('SMTP_SECURITY') or 'starttls').strip().lower(),
            'smtp_port': env('SMTP_PORT') or 587,
            'timeout_seconds': env('SMTP_TIMEOUT_SECONDS') or 10,
            'smtp_host': (env('SMTP_HOST') or '').strip() or None,
            'smtp_username': (env('SMTP_USERNAME') or '').strip() or None,
            'smtp_password': env('SMTP_PASSWORD') or None,
        }
        if env('EMAIL_FROM'):
            values['sender'] = env('EMAIL_FROM')
        if env('EMAIL_OUTBOX_DIR'):
            values['outbox_dir'] = Path(env('EMAIL_OUTBOX_DIR')).expanduser()
        return cls(**values)


@dataclass(frozen=True)
class Message:
    to: str
    subject: str
    body: str


class Mailer:
    def __init__(self, settings: EmailSettings | None = None, smtp_factory=None):
        self._settings = settings
        self._smtp_factory = smtp_factory

    @property
    def settings(self) -> EmailSettings:
        if self._settings is None:
            self._settings = EmailSettings.from_environment()
        return self._settings

    def send(self, message: Message) -> Delivery:
        try:
            settings = self.settings
        except ValueError:
            logger.warning('Email delivery is misconfigured; message not sent.')
            return 'failed'
        if settings.delivery == 'disabled':
            return 'skipped'
        if any(ch in message.to + message.subject for ch in '\r\n'):
            return 'failed'
        email = EmailMessage()
        email['From'], email['To'], email['Subject'] = settings.sender, message.to, message.subject
        email['Message-ID'] = make_msgid(domain=settings.sender.rsplit('@', 1)[-1].strip('> ') or 'localhost')
        email['Auto-Submitted'] = 'auto-generated'
        email.set_content(message.body)
        try:
            if settings.delivery == 'outbox':
                self._write_outbox(settings, email)
            else:
                self._send_smtp(settings, email)
            return 'sent'
        except Exception as error:  # Never propagate: delivery failures are reported, not fatal.
            logger.warning('Email delivery failed (%s).', type(error).__name__)
            return 'failed'

    @staticmethod
    def _write_outbox(settings: EmailSettings, email: EmailMessage) -> None:
        directory = settings.outbox_dir
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Existing directories can have permissive modes; never follow a symlink
        # or publish a bearer link somewhere another local user can read it.
        directory_fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            if os.fstat(directory_fd).st_uid!=os.getuid():raise OSError('Unsafe outbox owner')
            os.fchmod(directory_fd,0o700)
            name=f'{secrets.token_hex(8)}.eml'
            descriptor=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory_fd)
            with os.fdopen(descriptor,'wb') as handle:
                handle.write(bytes(email));handle.flush();os.fsync(handle.fileno())
            os.fsync(directory_fd)
        finally:os.close(directory_fd)

    def _send_smtp(self, settings: EmailSettings, email: EmailMessage) -> None:
        context = ssl.create_default_context()
        factory = self._smtp_factory or (smtplib.SMTP_SSL if settings.smtp_security == 'tls' else smtplib.SMTP)
        kwargs = {'timeout': settings.timeout_seconds}
        if settings.smtp_security == 'tls':
            kwargs['context'] = context
        with factory(settings.smtp_host, settings.smtp_port, **kwargs) as client:
            if settings.smtp_security == 'starttls':
                client.starttls(context=context)
            if settings.smtp_username and settings.smtp_password:
                client.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            client.send_message(email)


# ---------- message templates (plain text; no user-controlled HTML) ----------
SIGN_OFF = '\n\n— PR Review Assistant\nThis is an automated message. If you did not expect it, you can ignore it.'


def _hello(name: str) -> str:
    return f'Hello {name},\n\n'


def verification(to: str, name: str, link: str, hours: int) -> Message:
    return Message(to, 'Verify your email address',
        _hello(name) + f'Confirm this email address for your PR Review Assistant account:\n\n{link}\n\n'
        f'The link works once and expires in {hours} hours. After you verify, an administrator '
        'reviews your request before you can sign in.' + SIGN_OFF)


def email_change(to: str, name: str, link: str, hours: int) -> Message:
    return Message(to, 'Confirm your new email address',
        _hello(name) + f'Confirm that you want to use this address for your PR Review Assistant account:\n\n{link}\n\n'
        f'The link works once and expires in {hours} hours. Your current address stays active until you confirm.' + SIGN_OFF)


def email_changed(to: str, name: str, new_address: str) -> Message:
    masked = mask(new_address)
    return Message(to, 'Your email address was changed',
        _hello(name) + f'The email address on your PR Review Assistant account was changed to {masked}. '
        'All sessions were signed out.\n\nIf you did not make this change, contact an administrator immediately.' + SIGN_OFF)


def already_registered(to: str, name: str, login_link: str, reset_link: str) -> Message:
    return Message(to, 'Account request for an existing address',
        _hello(name) + 'Someone tried to register a new account with this email address, which already has an account.\n\n'
        f'Sign in: {login_link}\nForgot your password? {reset_link}\n\nNo changes were made.' + SIGN_OFF)


def approved(to: str, name: str, login_link: str) -> Message:
    return Message(to, 'Your account was approved',
        _hello(name) + f'An administrator approved your PR Review Assistant account. You can sign in now:\n\n{login_link}' + SIGN_OFF)


def rejected(to: str, name: str) -> Message:
    return Message(to, 'Your account request was not approved',
        _hello(name) + 'An administrator reviewed your PR Review Assistant account request and did not approve it. '
        'Contact the administrator if you believe this is a mistake.' + SIGN_OFF)


def password_reset(to: str, name: str, link: str, minutes: int) -> Message:
    return Message(to, 'Reset your password',
        _hello(name) + f'Use this single-use link to choose a new password:\n\n{link}\n\n'
        f'It expires in {minutes} minutes and signs out every existing session. '
        'If you did not ask for a reset, ignore this message; your password stays the same.' + SIGN_OFF)


def password_changed(to: str, name: str) -> Message:
    return Message(to, 'Your password was changed',
        _hello(name) + 'The password for your PR Review Assistant account was just changed and other sessions were signed out.\n\n'
        'If you did not make this change, reset your password or contact an administrator immediately.' + SIGN_OFF)


def mask(address: str) -> str:
    local, _, domain = address.partition('@')
    return f'{local[:1]}{"*" * max(1, min(len(local) - 1, 6))}@{domain}'


def get_mailer() -> Mailer:
    return Mailer()
