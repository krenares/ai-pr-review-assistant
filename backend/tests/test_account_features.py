"""Email verification, notifications, account settings and GitHub OAuth connections.

Disposable SQLite and synthetic identities only. Email uses an in-memory mailer or a temporary
outbox; GitHub is an httpx.MockTransport. No network, provider or real account is touched.
"""

import asyncio
from datetime import timedelta
import json
import logging
import os
from pathlib import Path
import re
import stat
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from pydantic import SecretStr
import httpx
from sqlalchemy import select, text

import main
from account_models import EmailVerification, GitHubConnection, GitHubOAuthState, SessionDevice
from auth_models import AuthEvent, PasswordResetToken, User, UserSession
from auth_routes import SESSION_COOKIE
from auth_service import AuthError, Notice, device_label, digest
from email_service import EmailSettings, Mailer, Message, get_mailer, public_app_url
from github_oauth import GitHubOAuthError, GitHubOAuthService, OAuthSettings, pkce_challenge
from github_routes import get_github_oauth_service
from main import github_service_for
from user_github_service import UserGitHubService
from github_service import GitHubError, GitHubService, Settings
from notifications import deliver, render
from test_auth import PASSWORD, ApiFixture, AuthFixture

TOKEN = re.compile(r'#token=([A-Za-z0-9_-]{20,})')
CLIENT_ID = 'Iv1.synthetic01'
ACCESS = 'gho_synthetic_access_token_0001'
REFRESHED = 'ghu_synthetic_refreshed_token_02'


class FakeMailer:
    def __init__(self, outcome='sent'):
        self.outcome, self.sent = outcome, []

    def send(self, message):
        self.sent.append(message)
        return self.outcome

    def token(self, index=-1):
        return TOKEN.search(self.sent[index].body).group(1)


def verified_account(test, email, *, verified=True, **kwargs):
    user_id = AuthFixture.account(test, email, **kwargs)
    if verified:
        with test.factory() as session:
            session.get(EmailVerification, user_id).verified_at = test.clock()
            session.commit()
    return user_id


class FeatureFixture(AuthFixture):
    """Same disposable database as test_auth, stamped at the account-features revision."""

    def setUp(self):
        super().setUp()
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num = '0008_account_integrations'"))

    def account(self, email, *, role='user', status='active', password=PASSWORD, verified=True):
        return verified_account(self, email, role=role, status=status, password=password, verified=verified)

    def row(self, model, key):
        with self.factory() as session:
            return session.get(model, key)


class EmailVerificationTests(FeatureFixture, unittest.TestCase):
    def test_registration_requires_verification_then_approval_then_sign_in(self):
        notice = self.service.register('new@example.com', 'New Person', PASSWORD, 'client-1')
        self.assertEqual((notice.kind, notice.to), ('verify', 'new@example.com'))
        user_id = notice.user_id
        row = self.row(EmailVerification, user_id)
        self.assertEqual(row.token_hash, digest(notice.token))  # Only the hash is stored.
        self.assertNotIn(notice.token, repr(notice))
        admin = self.account('admin@example.com', role='admin')
        principal = self.service.login('admin@example.com', PASSWORD, 'c').principal
        with self.assertRaises(AuthError) as blocked:
            self.service.set_status(principal, user_id, 'approve')
        self.assertEqual(blocked.exception.status, 409)
        self.assertEqual(self.service.verify_email(notice.token, 'c').status, 'verified')
        self.assertEqual(self.service.verify_email(notice.token, 'c').status, 'already_verified')  # Duplicate click.
        with self.assertRaises(AuthError) as pending:
            self.service.login('new@example.com', PASSWORD, 'c')
        self.assertIn('awaiting administrator approval', pending.exception.message)
        self.service.set_status(principal, user_id, 'approve')
        self.assertEqual(self.service.login('new@example.com', PASSWORD, 'c').principal.user.email, 'new@example.com')
        self.assertIsNotNone(admin)

    def test_unverified_active_account_cannot_sign_in(self):
        user_id = self.account('late@example.com', verified=False)
        with self.assertRaises(AuthError) as failure:
            self.service.login('late@example.com', PASSWORD, 'c')
        self.assertEqual(failure.exception.status, 403)
        self.assertIn('Verify your email', failure.exception.message)
        self.assertIsNotNone(user_id)

    def test_grandfathered_accounts_and_older_schema_are_unaffected(self):
        user_id = self.account('old@example.com')
        with self.factory() as session:  # Pre-0008 accounts have no verification row.
            session.delete(session.get(EmailVerification, user_id))
            session.commit()
        self.service.login('old@example.com', PASSWORD, 'c')
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num = '0007_developer_quotas'"))
        self.assertIsNone(self.service.register('fresh@example.com', 'Fresh', PASSWORD, 'c'))
        self.assertEqual(self.count(EmailVerification), 0)
        with self.assertRaises(AuthError) as unavailable:
            self.service.verify_email('x' * 43, 'c')
        self.assertEqual(unavailable.exception.status, 503)

    def test_expired_invalid_and_throttled_links(self):
        notice = self.service.register('slow@example.com', 'Slow', PASSWORD, 'c')
        self.clock.advance(hours=24, seconds=1)
        with self.assertRaises(AuthError) as expired:
            self.service.verify_email(notice.token, 'client-x')
        self.assertEqual(expired.exception.status, 400)
        for _ in range(9):
            with self.assertRaises(AuthError):
                self.service.verify_email('not-a-real-token-value-000', 'client-x')
        with self.assertRaises(AuthError) as locked:
            self.service.verify_email(notice.token, 'client-x')
        self.assertEqual(locked.exception.status, 429)

    def test_resend_rotates_link_respects_cooldown_and_is_generic(self):
        first = self.service.register('again@example.com', 'Again', PASSWORD, 'c')
        self.assertIsNone(self.service.resend_verification('again@example.com', 'c'))  # Within a minute.
        self.clock.advance(seconds=61)
        second = self.service.resend_verification('again@example.com', 'c')
        self.assertEqual(second.kind, 'verify')
        with self.assertRaises(AuthError):
            self.service.verify_email(first.token, 'c')  # Rotated: older link stops working.
        self.assertEqual(self.service.verify_email(second.token, 'c').status, 'verified')
        for address in ('again@example.com', 'nobody@example.com', 'not-an-email'):
            self.assertIsNone(self.service.resend_verification(address, 'c'))

    def test_existing_address_gets_a_notice_not_a_second_account(self):
        self.account('taken@example.com')
        notice = self.service.register('taken@example.com', 'Intruder', 'another-Passphrase-77', 'c')
        self.assertEqual(notice.kind, 'already_registered')
        self.assertIsNone(self.service.register('taken@example.com', 'Intruder', 'another-Passphrase-77', 'c'))  # Hourly.
        self.assertEqual(self.count(User, User.email == 'taken@example.com'), 1)
        self.clock.advance(hours=1, seconds=1)
        self.assertEqual(self.service.register('taken@example.com', 'Intruder', 'another-Passphrase-77', 'c').kind, 'already_registered')

    def test_rejected_or_deactivated_accounts_cannot_verify(self):
        notice = self.service.register('gone@example.com', 'Gone', PASSWORD, 'c')
        with self.factory() as session:
            session.get(User, notice.user_id).status = 'rejected'
            session.commit()
        with self.assertRaises(AuthError):
            self.service.verify_email(notice.token, 'c')


class EmailChangeAndResetTests(FeatureFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.user_id = self.account('member@example.com')
        self.principal = self.service.login('member@example.com', PASSWORD, 'c').principal

    def test_email_change_needs_password_and_confirmation_then_signs_out_everywhere(self):
        with self.assertRaises(AuthError) as wrong:
            self.service.request_email_change(self.principal, 'new@example.com', 'wrong-password-value', 'c')
        self.assertEqual(wrong.exception.status, 400)
        reset = self.service.issue_reset(self.user_id, None)
        notice = self.service.request_email_change(self.principal, 'New@Example.com', PASSWORD, 'c')
        self.assertEqual((notice.kind, notice.to), ('email_change', 'new@example.com'))
        status = self.service.email_status(self.principal)
        self.assertEqual((status.email, status.verified, status.pending_email), ('member@example.com', True, 'new@example.com'))
        self.service.login('member@example.com', PASSWORD, 'c')  # Old address still works until confirmed.
        result = self.service.verify_email(notice.token, 'c')
        self.assertEqual(result.status, 'email_changed')
        self.assertEqual((result.notice.kind, result.notice.to, result.notice.detail), ('email_changed', 'member@example.com', 'new@example.com'))
        self.assertEqual(self.count(UserSession, UserSession.user_id == self.user_id, UserSession.revoked_at.is_(None)), 0)
        self.assertIsNone(self.service.resolve('anything'))
        with self.assertRaises(AuthError):
            self.service.confirm_reset(reset.token, 'Brand-new-passphrase-9', 'c')  # Link sent to the old address.
        self.service.login('new@example.com', PASSWORD, 'c')
        with self.assertRaises(AuthError):
            self.service.login('member@example.com', PASSWORD, 'c')

    def test_taken_address_reveals_nothing_and_race_is_refused(self):
        self.account('other@example.com')
        self.assertIsNone(self.service.request_email_change(self.principal, 'other@example.com', PASSWORD, 'c'))
        notice = self.service.request_email_change(self.principal, 'free@example.com', PASSWORD, 'c')
        self.account('free@example.com')  # Someone registers it before confirmation.
        with self.assertRaises(AuthError) as race:
            self.service.verify_email(notice.token, 'c')
        self.assertEqual(race.exception.status, 409)
        with self.assertRaises(AuthError):
            self.service.request_email_change(self.principal, 'member@example.com', PASSWORD, 'c')

    def test_self_service_reset_is_generic_throttled_and_single_use(self):
        notice = self.service.request_password_reset('member@example.com', 'c')
        self.assertEqual(notice.kind, 'reset')
        self.assertIsNone(self.service.request_password_reset('member@example.com', 'c'))  # One per minute.
        self.assertIsNone(self.service.request_password_reset('missing@example.com', 'c'))
        self.account('waiting@example.com', status='pending')
        self.assertIsNone(self.service.request_password_reset('waiting@example.com', 'c'))
        changed = self.service.confirm_reset(notice.token, 'Brand-new-passphrase-9', 'c')
        self.assertEqual((changed.kind, changed.to), ('password_changed', 'member@example.com'))
        with self.assertRaises(AuthError):
            self.service.confirm_reset(notice.token, 'Another-new-passphrase-8', 'c')
        for _ in range(25):
            try:
                self.service.request_password_reset('spray@example.com', 'sprayer')
            except AuthError as error:
                self.assertEqual(error.status, 429)
                break
        else:
            self.fail('Reset requests were never throttled.')


class SessionManagementTests(FeatureFixture, unittest.TestCase):
    def test_individual_and_all_session_sign_out_stay_within_the_account(self):
        self.account('a@example.com')
        self.account('b@example.com')
        ua = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0) AppleWebKit/605.1.15 Chrome/150.0 Safari/537.36'
        first = self.service.login('a@example.com', PASSWORD, 'c', ua).principal
        second = self.service.login('a@example.com', PASSWORD, 'c').principal
        other = self.service.login('b@example.com', PASSWORD, 'c').principal
        listed = {item.id: item for item in self.service.sessions_for(first)}
        self.assertEqual(listed[first.session_id].device, 'Chrome on macOS')
        self.assertIsNone(listed[second.session_id].device)
        self.assertEqual(self.row(SessionDevice, first.session_id).label, 'Chrome on macOS')  # Label only, never the raw agent.
        with self.assertRaises(AuthError) as foreign:
            self.service.revoke_session(first, other.session_id)
        self.assertEqual(foreign.exception.status, 404)
        self.assertFalse(self.service.revoke_session(first, second.session_id))
        self.assertTrue(self.service.revoke_session(first, first.session_id))
        third = self.service.login('a@example.com', PASSWORD, 'c').principal
        self.service.login('a@example.com', PASSWORD, 'c')
        self.assertEqual(self.service.revoke_all_sessions(third), 2)
        self.assertEqual(self.count(UserSession, UserSession.id == other.session_id, UserSession.revoked_at.is_(None)), 1)

    def test_device_labels_use_a_fixed_vocabulary(self):
        self.assertEqual(device_label('Mozilla/5.0 (iPhone; CPU iPhone OS 19_0) Version/19.0 Mobile Safari/604.1'), 'Safari on iOS')
        self.assertEqual(device_label('Mozilla/5.0 (Windows NT 10.0) Firefox/150.0'), 'Firefox on Windows')
        self.assertEqual(device_label('Mozilla/5.0 (X11; Linux x86_64) Chrome/150.0 Edg/150.0'), 'Edge on Linux')
        self.assertIsNone(device_label('<script>alert(1)</script>'))
        self.assertIsNone(device_label(None))


class MailerTests(unittest.TestCase):
    def test_outbox_files_are_private_and_nothing_is_logged(self):
        with tempfile.TemporaryDirectory() as directory, self.assertLogs('email_service', logging.WARNING) as logs:
            outbox = Path(directory) / 'outbox'
            mailer = Mailer(EmailSettings(delivery='outbox', outbox_dir=outbox))
            self.assertEqual(mailer.send(Message('a@example.com', 'Verify', 'link #token=secret-token-value-123')), 'sent')
            files = list(outbox.iterdir())
            self.assertEqual(len(files), 1)
            self.assertEqual(stat.S_IMODE(files[0].stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(outbox.stat().st_mode), 0o700)
            self.assertIn('secret-token-value-123', files[0].read_text())
            logging.getLogger('email_service').warning('sentinel')
        self.assertFalse(any('secret-token' in line for line in logs.output))

    def test_disabled_failures_and_header_injection(self):
        self.assertEqual(Mailer(EmailSettings(delivery='disabled')).send(Message('a@example.com', 's', 'b')), 'skipped')

        class Broken:
            def __init__(self, *args, **kwargs):
                raise OSError('connection refused')
        smtp = EmailSettings(delivery='smtp', smtp_host='smtp.example.com')
        with self.assertLogs('email_service', logging.WARNING) as logs:
            self.assertEqual(Mailer(smtp, smtp_factory=Broken).send(Message('a@example.com', 's', 'token-xyz')), 'failed')
        self.assertNotIn('token-xyz', ''.join(logs.output))
        self.assertEqual(Mailer(smtp, smtp_factory=Broken).send(Message('a@example.com\r\nBcc: x@evil.test', 's', 'b')), 'failed')

    def test_smtp_uses_starttls_and_login_without_exposing_password(self):
        calls = []

        class Recorder:
            def __init__(self, host, port, **kwargs):
                calls.append(('connect', host, port, kwargs['timeout']))
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False
            def starttls(self, context):
                calls.append(('starttls', context.check_hostname))
            def login(self, user, password):
                calls.append(('login', user, bool(password)))
            def send_message(self, message):
                calls.append(('send', message['To']))
        settings = EmailSettings(delivery='smtp', smtp_host='smtp.example.com', smtp_username='mailer', smtp_password='synthetic-secret')
        self.assertNotIn('synthetic-secret', repr(settings) + settings.model_dump_json())
        self.assertEqual(Mailer(settings, smtp_factory=Recorder).send(Message('a@example.com', 'Subject', 'Body')), 'sent')
        self.assertEqual([c[0] for c in calls], ['connect', 'starttls', 'login', 'send'])
        self.assertTrue(calls[1][1])  # Hostname verification on.

    def test_configuration_fails_closed(self):
        with self.assertRaises(ValueError):
            EmailSettings(delivery='smtp')
        with self.assertRaises(ValueError):
            EmailSettings(delivery='smtp', smtp_host='smtp.example.com', smtp_security='none')
        with self.assertRaises(ValueError):
            EmailSettings(delivery='smtp', smtp_host='smtp.example.com', smtp_username='only-user')
        EmailSettings(delivery='smtp', smtp_host='127.0.0.1', smtp_security='none')
        for value in ('http://reviews.example.com', 'https://x.example.com/path', 'javascript:alert(1)', 'https://u:p@x.example.com'):
            with patch.dict(os.environ, {'PUBLIC_APP_URL': value}), self.assertRaises(ValueError):
                public_app_url()
        with patch.dict(os.environ, {'EMAIL_DELIVERY': 'smtp', 'SMTP_HOST': ''}):
            self.assertEqual(Mailer().send(Message('a@example.com', 's', 'b')), 'failed')

    def test_links_use_the_fragment_and_configured_origin(self):
        with patch.dict(os.environ, {'PUBLIC_APP_URL': 'https://reviews.example.com/'}):
            message = render(Notice('verify', 'a@example.com', 'A', token='t' * 43))
            self.assertIn('https://reviews.example.com/verify-email#token=' + 't' * 43, message.body)
            reset = render(Notice('reset', 'a@example.com', 'A', token='r' * 43))
            self.assertIn('/reset-password#token=', reset.body)
            changed = render(Notice('email_changed', 'old@example.com', 'A', detail='newaddress@example.com'))
            self.assertNotIn('newaddress@example.com', changed.body)  # Masked for the old inbox.


class NotificationApiTests(ApiFixture, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num = '0008_account_integrations'"))
        self.mailer = FakeMailer()
        main.app.dependency_overrides[get_mailer] = lambda: self.mailer
        self.addCleanup(main.app.dependency_overrides.pop, get_mailer, None)

    def account(self, email, *, verified=True, **kwargs):
        return verified_account(self, email, verified=verified, **kwargs)

    async def test_registration_verification_approval_and_rejection_emails(self):
        self.account('admin@example.com', role='admin')
        async with self.client() as client:
            new = await client.post('/api/auth/register', json={'email': 'dev@example.com', 'display_name': 'Dev', 'password': PASSWORD})
            same = await client.post('/api/auth/register', json={'email': 'admin@example.com', 'display_name': 'X', 'password': PASSWORD})
            self.assertEqual((new.status_code, new.json()), (same.status_code, same.json()))  # No enumeration.
            self.assertIn('verification link', new.json()['message'])
            self.assertEqual([m.subject for m in self.mailer.sent], ['Verify your email address', 'Account request for an existing address'])
            token = self.mailer.token(0)
            blocked = await client.post('/api/auth/login', json={'email': 'dev@example.com', 'password': PASSWORD})
            self.assertEqual(blocked.status_code, 403)
            self.assertIn('Verify your email', blocked.json()['detail'])
            csrf = await self.sign_in(client, 'admin@example.com')
            accounts = (await client.get('/api/admin/users')).json()
            dev = next(a for a in accounts if a['email'] == 'dev@example.com')
            self.assertFalse(dev['email_verified'])
            refused = await client.post(f'/api/admin/users/{dev["id"]}/approve', headers={'X-CSRF-Token': csrf})
            self.assertEqual(refused.status_code, 409)
            verified = await client.post('/api/auth/verify-email', json={'token': token})
            self.assertEqual(verified.json()['status'], 'verified')
            self.assertEqual((await client.post('/api/auth/verify-email', json={'token': token})).json()['status'], 'already_verified')
            approved = await client.post(f'/api/admin/users/{dev["id"]}/approve', headers={'X-CSRF-Token': csrf})
            self.assertEqual((approved.status_code, approved.json()['notification']), (200, 'sent'))
            self.assertEqual(self.mailer.sent[-1].subject, 'Your account was approved')
            await client.post('/api/auth/register', json={'email': 'no@example.com', 'display_name': 'No', 'password': PASSWORD})
            no_id = next(a['id'] for a in (await client.get('/api/admin/users')).json() if a['email'] == 'no@example.com')
            self.mailer.outcome = 'failed'
            rejected = await client.post(f'/api/admin/users/{no_id}/reject', headers={'X-CSRF-Token': csrf})
            self.assertEqual((rejected.status_code, rejected.json()['notification']), (200, 'failed'))  # Action still applies.
            self.assertEqual(self.mailer.sent[-1].subject, 'Your account request was not approved')
        with self.factory() as session:
            events = session.scalars(select(AuthEvent.event)).all()
        self.assertIn('email_failed_rejected', events)
        self.assertFalse(any(token in event for event in events))

    async def test_admin_reset_link_is_hidden_once_emailed(self):
        self.account('admin@example.com', role='admin')
        target = self.account('member@example.com')
        async with self.client() as client:
            csrf = await self.sign_in(client, 'admin@example.com')
            emailed = (await client.post(f'/api/admin/users/{target}/password-reset', headers={'X-CSRF-Token': csrf})).json()
            self.assertEqual((emailed['notification'], emailed['reset_token']), ('sent', None))
            self.assertEqual(self.mailer.sent[-1].subject, 'Reset your password')
            self.mailer.outcome = 'failed'
            fallback = (await client.post(f'/api/admin/users/{target}/password-reset', headers={'X-CSRF-Token': csrf})).json()
            self.assertEqual(fallback['notification'], 'failed')
            self.assertGreaterEqual(len(fallback['reset_token']), 40)

    async def test_forgot_password_and_resend_are_generic(self):
        self.account('member@example.com')
        async with self.client() as client:
            known = await client.post('/api/auth/password-reset/request', json={'email': 'member@example.com'})
            unknown = await client.post('/api/auth/password-reset/request', json={'email': 'ghost@example.com'})
            self.assertEqual((known.status_code, known.json()), (unknown.status_code, unknown.json()))
            self.assertEqual(len(self.mailer.sent), 1)
            confirmed = await client.post('/api/auth/password-reset/confirm', json={'token': self.mailer.token(), 'password': 'Brand-new-passphrase-9'})
            self.assertEqual(confirmed.status_code, 200)
            self.assertEqual(self.mailer.sent[-1].subject, 'Your password was changed')
            resend = await client.post('/api/auth/verify-email/resend', json={'email': 'ghost@example.com'})
            self.assertEqual(resend.status_code, 202)

    async def test_account_email_change_and_session_routes(self):
        self.account('member@example.com')
        async with self.client() as client:
            client.headers['User-Agent'] = 'Mozilla/5.0 (Windows NT 10.0) Firefox/150.0'
            csrf = await self.sign_in(client, 'member@example.com')
            status = (await client.get('/api/account/email')).json()
            self.assertEqual(status, {'email': 'member@example.com', 'verified': True, 'pending_email': None, 'available': True})
            no_csrf = await client.post('/api/account/email', json={'new_email': 'n@example.com', 'current_password': PASSWORD})
            self.assertEqual(no_csrf.status_code, 403)
            wrong = await client.post('/api/account/email', headers={'X-CSRF-Token': csrf},
                                      json={'new_email': 'n@example.com', 'current_password': 'wrong-password-value'})
            self.assertEqual(wrong.status_code, 400)
            changed = await client.post('/api/account/email', headers={'X-CSRF-Token': csrf},
                                        json={'new_email': 'n@example.com', 'current_password': PASSWORD})
            self.assertEqual(changed.json()['delivery'], 'sent')
            self.assertEqual(self.mailer.sent[-1].to, 'n@example.com')
            sessions = (await client.get('/api/account/sessions')).json()
            self.assertEqual(sessions[0]['device'], 'Firefox on Windows')
            confirmed = await client.post('/api/auth/verify-email', json={'token': self.mailer.token()})
            self.assertEqual(confirmed.json()['status'], 'email_changed')
            self.assertEqual(self.mailer.sent[-1].to, 'member@example.com')
            self.assertEqual((await client.get('/api/account/sessions')).status_code, 401)
            client.cookies.clear()
            csrf = await self.sign_in(client, 'n@example.com')
            current = (await client.get('/api/account/sessions')).json()[0]['id']
            out = await client.post(f'/api/account/sessions/{current}/revoke', headers={'X-CSRF-Token': csrf})
            self.assertEqual(out.json()['message'], 'Signed out of this device.')
            self.assertIn(f'{SESSION_COOKIE}=""', out.headers['set-cookie'])
            client.cookies.clear()
            csrf = await self.sign_in(client, 'n@example.com')
            everywhere = await client.post('/api/account/sessions/revoke-all', headers={'X-CSRF-Token': csrf})
            self.assertEqual(everywhere.status_code, 200)
            self.assertEqual((await client.get('/api/account/sessions')).status_code, 401)


# ---------------------------------------------------------------- GitHub OAuth
class FakeGitHub:
    """Minimal GitHub double. Records requests without network access."""

    def __init__(self):
        self.requests, self.user, self.token_response = [], {'id': 4242, 'login': 'octo-dev'}, None
        self.grant_status = 204

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        if (host, path) == ('github.com', '/login/oauth/access_token'):
            form = parse_qs(request.content.decode())
            if 'refresh_token' in form:
                return httpx.Response(200, json={'access_token': REFRESHED, 'scope': '', 'expires_in': 28800,
                                                 'refresh_token': 'ghr_second_refresh_000', 'refresh_token_expires_in': 15897600})
            return httpx.Response(200, json=self.token_response or {'access_token': ACCESS, 'scope': '', 'token_type': 'bearer'})
        if host != 'api.github.com':
            return httpx.Response(599)
        if path == '/user':
            return httpx.Response(200, json=self.user)
        if path == '/user/repos':
            return httpx.Response(200, json=[
                {'full_name': 'octo-dev/private-app', 'private': True, 'html_url': 'https://github.com/octo-dev/private-app', 'updated_at': '2026-11-01T00:00:00Z'},
                {'full_name': 'bad name', 'private': False, 'html_url': 'https://evil.example/x'},
                {'full_name': 'octo-dev/spoof', 'private': False, 'html_url': 'https://evil.example/octo-dev/spoof'}])
        if request.method == 'DELETE' and path == f'/applications/{CLIENT_ID}/grant':
            return httpx.Response(self.grant_status)
        if path == '/repos/octo-dev/private-app/pulls/7':
            return httpx.Response(200, json={'number': 7, 'title': 'Private change', 'body': None, 'user': {'login': 'octo-dev'},
                'state': 'open', 'head': {'ref': 'feature'}, 'base': {'ref': 'main', 'repo': {'private': True}},
                'changed_files': 1, 'additions': 1, 'deletions': 0})
        if path == '/repos/octo-dev/private-app/pulls/7/files':
            return httpx.Response(200, json=[{'filename': 'app.py', 'status': 'modified', 'additions': 1, 'deletions': 0, 'patch': '@@ -1 +1 @@\n+x'}])
        return httpx.Response(404)


class GitHubFixture(FeatureFixture):
    def setUp(self):
        super().setUp()
        self.github = FakeGitHub()
        self.key = Fernet.generate_key().decode()
        self.settings = OAuthSettings(client_id=CLIENT_ID, client_secret='synthetic-client-secret', encryption_keys=self.key,
                                      redirect_uri='http://127.0.0.1:5173/api/github/oauth/callback')
        self.oauth = self.make_oauth(self.settings)
        self.user_id = self.account('member@example.com')
        self.principal = self.service.login('member@example.com', PASSWORD, 'c').principal

    def make_oauth(self, settings):
        return GitHubOAuthService(self.service, settings, sessions=self.service.sessions, clock=self.clock,
                                  transport=httpx.MockTransport(self.github))

    def start(self, principal=None):
        url = self.oauth.start(principal or self.principal, PASSWORD, 'c')
        return url, parse_qs(urlsplit(url).query)


class GitHubOAuthServiceTests(GitHubFixture, unittest.IsolatedAsyncioTestCase):
    async def test_full_flow_stores_only_encrypted_tokens(self):
        url, query = self.start()
        self.assertTrue(url.startswith('https://github.com/login/oauth/authorize?'))
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertEqual(query['allow_signup'], ['false'])
        self.assertNotIn('scope', query)  # Minimal permissions by default.
        state = query['state'][0]
        stored = self.row(GitHubOAuthState, digest(state))
        self.assertNotIn(state, stored.state_hash + stored.verifier_ciphertext)
        outcome = await self.oauth.complete(self.principal, 'synthetic-code', state, None)
        self.assertEqual(outcome, 'connected')
        exchange = parse_qs(self.github.requests[0].content.decode())
        self.assertEqual(pkce_challenge(exchange['code_verifier'][0]), query['code_challenge'][0])
        self.assertEqual(exchange['redirect_uri'], [self.settings.redirect_uri])
        row = self.row(GitHubConnection, self.user_id)
        self.assertEqual((row.github_user_id, row.github_login), (4242, 'octo-dev'))
        self.assertNotIn(ACCESS, row.token_ciphertext)
        self.assertEqual(await self.oauth.token_for(self.user_id), ACCESS)
        status = self.oauth.status(self.principal)
        self.assertEqual((status.connected, status.login), (True, 'octo-dev'))
        self.assertNotIn(ACCESS, repr(status))
        self.assertEqual(await self.oauth.complete(self.principal, 'synthetic-code', state, None), 'invalid')  # Single use.

    async def test_state_is_bound_to_session_and_expires(self):
        _, query = self.start()
        state = query['state'][0]
        other_device = self.service.login('member@example.com', PASSWORD, 'c').principal
        self.assertEqual(await self.oauth.complete(other_device, 'code', state, None), 'session')
        self.assertEqual(await self.oauth.complete(None, 'code', state, None), 'session')
        self.account('intruder@example.com')
        intruder = self.service.login('intruder@example.com', PASSWORD, 'c').principal
        self.assertEqual(await self.oauth.complete(intruder, 'code', state, None), 'session')
        self.assertIsNone(self.row(GitHubOAuthState, digest(state)).used_at)  # Not burned by the wrong session.
        self.clock.advance(minutes=11)
        self.assertEqual(await self.oauth.complete(self.principal, 'code', state, None), 'expired')
        _, query = self.start()
        self.assertEqual(await self.oauth.complete(self.principal, None, query['state'][0], 'access_denied'), 'denied')
        self.assertEqual(await self.oauth.complete(self.principal, 'code', 'forged-state-value-0000000', None), 'invalid')
        self.assertEqual(self.count(GitHubConnection), 0)
        self.assertFalse(any(r.url.host == 'github.com' for r in self.github.requests))  # No exchange happened.

    async def test_new_start_invalidates_older_link_and_requires_password(self):
        _, first = self.start()
        self.start()
        self.assertEqual(await self.oauth.complete(self.principal, 'code', first['state'][0], None), 'invalid')
        with self.assertRaises(AuthError) as wrong:
            self.oauth.start(self.principal, 'wrong-password-value', 'c')
        self.assertEqual(wrong.exception.status, 400)

    async def test_one_github_account_links_to_one_user_and_failures_store_nothing(self):
        _, query = self.start()
        self.assertEqual(await self.oauth.complete(self.principal, 'code', query['state'][0], None), 'connected')
        self.account('second@example.com')
        second = self.service.login('second@example.com', PASSWORD, 'c').principal
        _, query = self.start(second)
        self.assertEqual(await self.oauth.complete(second, 'code', query['state'][0], None), 'already_linked')
        self.github.token_response = {'error': 'bad_verification_code'}
        self.github.user = {'id': 99, 'login': 'someone-else'}
        _, query = self.start(second)
        self.assertEqual(await self.oauth.complete(second, 'code', query['state'][0], None), 'failed')
        self.github.token_response = None
        self.github.user = {'id': 99, 'login': '../../etc'}
        _, query = self.start(second)
        self.assertEqual(await self.oauth.complete(second, 'code', query['state'][0], None), 'failed')
        self.assertEqual(self.count(GitHubConnection), 1)

    async def test_expiring_tokens_refresh_and_expired_refresh_requires_reconnect(self):
        self.github.token_response = {'access_token': ACCESS, 'scope': '', 'expires_in': 3600,
                                      'refresh_token': 'ghr_first_refresh_0000', 'refresh_token_expires_in': 7200}
        _, query = self.start()
        await self.oauth.complete(self.principal, 'code', query['state'][0], None)
        self.assertEqual(await self.oauth.token_for(self.user_id), ACCESS)
        self.clock.advance(minutes=56)
        self.assertEqual(await self.oauth.token_for(self.user_id), REFRESHED)
        self.assertNotIn(REFRESHED, self.row(GitHubConnection, self.user_id).token_ciphertext)
        self.clock.advance(days=200)
        with self.assertRaises(GitHubOAuthError) as expired:
            await self.oauth.token_for(self.user_id)
        self.assertEqual(expired.exception.status, 409)

    async def test_disconnect_requires_password_and_revokes_the_grant(self):
        _, query = self.start()
        await self.oauth.complete(self.principal, 'code', query['state'][0], None)
        with self.assertRaises(AuthError):
            await self.oauth.disconnect(self.principal, 'wrong-password-value', 'c')
        self.assertEqual(self.count(GitHubConnection), 1)
        self.assertTrue(await self.oauth.disconnect(self.principal, PASSWORD, 'c'))
        revoke = self.github.requests[-1]
        self.assertEqual((revoke.method, revoke.url.path), ('DELETE', f'/applications/{CLIENT_ID}/grant'))
        self.assertTrue(revoke.headers['authorization'].startswith('Basic '))
        self.assertEqual(json.loads(revoke.content), {'access_token': ACCESS})
        self.assertEqual(self.count(GitHubConnection), 0)
        with self.assertRaises(GitHubOAuthError) as missing:
            await self.oauth.disconnect(self.principal, PASSWORD, 'c')
        self.assertEqual(missing.exception.status, 404)

    async def test_unconfigured_or_bad_key_fails_closed(self):
        unconfigured = self.make_oauth(OAuthSettings(redirect_uri=self.settings.redirect_uri))
        self.assertFalse(unconfigured.status(self.principal).configured)
        with self.assertRaises(GitHubOAuthError) as off:
            unconfigured.start(self.principal, PASSWORD, 'c')
        self.assertEqual(off.exception.status, 503)
        self.assertIsNone(await unconfigured.token_for(self.user_id))
        bad = self.make_oauth(self.settings.model_copy(update={'encryption_keys': SecretStr('not-a-fernet-key')}))
        with self.assertRaises(GitHubOAuthError):
            bad.start(self.principal, PASSWORD, 'c')
        for redirect in ('http://reviews.example.com/cb', 'https://x.example.com/cb?next=1', 'ftp://x/cb'):
            with self.assertRaises(ValueError):
                OAuthSettings(redirect_uri=redirect)
        with self.assertRaises(ValueError):
            OAuthSettings(redirect_uri=self.settings.redirect_uri, scopes=('admin:org',))

    async def test_key_rotation_keeps_existing_connections_readable(self):
        _, query = self.start()
        await self.oauth.complete(self.principal, 'code', query['state'][0], None)
        rotated = self.make_oauth(self.settings.model_copy(update={'encryption_keys': SecretStr(Fernet.generate_key().decode() + ',' + self.key)}))
        self.assertEqual(await rotated.token_for(self.user_id), ACCESS)

    async def test_connected_account_reads_private_pull_requests_only_for_its_owner(self):
        _, query = self.start()
        await self.oauth.complete(self.principal, 'code', query['state'][0], None)
        transport = httpx.MockTransport(self.github)
        with patch.dict(os.environ, {'GITHUB_TOKEN': ''}):
            own = await github_service_for(self.principal, self.oauth)
        self.assertIsInstance(own, UserGitHubService)
        self.assertNotIn(ACCESS, repr(own.settings) + own.settings.model_dump_json())
        own.transport = transport
        pr = await own.fetch('https://github.com/octo-dev/private-app/pull/7')
        self.assertEqual((pr.number, len(pr.files)), (7, 1))
        self.assertEqual(self.github.requests[-1].headers['authorization'], f'Bearer {ACCESS}')
        self.account('other@example.com')
        other = self.service.login('other@example.com', PASSWORD, 'c').principal
        with patch.dict(os.environ, {'GITHUB_TOKEN': ''}):
            theirs = await github_service_for(other, self.oauth)
        self.assertIs(type(theirs), GitHubService)  # Unchanged public-only service.
        theirs.transport = transport
        with self.assertRaises(GitHubError) as public_only:
            await theirs.fetch('https://github.com/octo-dev/private-app/pull/7')
        self.assertEqual(public_only.exception.status_code, 403)
        own.transport = httpx.MockTransport(lambda request: httpx.Response(404))
        with self.assertRaises(GitHubError) as missing:
            await own.fetch('https://github.com/octo-dev/private-app/pull/8')
        self.assertIn('connected GitHub account', missing.exception.message)
        own.transport = httpx.MockTransport(lambda request: httpx.Response(401))
        with self.assertRaises(GitHubError) as revoked:
            await own.fetch('https://github.com/octo-dev/private-app/pull/8')
        self.assertEqual(revoked.exception.status_code, 409)
        repos = await self.oauth.repositories(self.principal)
        self.assertEqual([r.full_name for r in repos], ['octo-dev/private-app'])  # Malformed and spoofed entries dropped.


class GitHubRouteTests(ApiFixture, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num = '0008_account_integrations'"))
        self.github = FakeGitHub()
        settings = OAuthSettings(client_id=CLIENT_ID, client_secret='synthetic-client-secret', encryption_keys=Fernet.generate_key().decode(),
                                 redirect_uri='http://127.0.0.1:5173/api/github/oauth/callback')
        self.oauth = GitHubOAuthService(self.service, settings, sessions=self.service.sessions, clock=self.clock,
                                        transport=httpx.MockTransport(self.github))
        main.app.dependency_overrides[get_github_oauth_service] = lambda: self.oauth
        self.addCleanup(main.app.dependency_overrides.pop, get_github_oauth_service, None)
        verified_account(self, 'member@example.com')

    async def test_connect_callback_repositories_and_disconnect_over_http(self):
        async with self.client() as client:
            self.assertEqual((await client.get('/api/github/connection')).status_code, 401)
            csrf = await self.sign_in(client, 'member@example.com')
            self.assertFalse((await client.get('/api/github/connection')).json()['connected'])
            no_csrf = await client.post('/api/github/oauth/start', json={'current_password': PASSWORD})
            self.assertEqual(no_csrf.status_code, 403)
            started = await client.post('/api/github/oauth/start', headers={'X-CSRF-Token': csrf}, json={'current_password': PASSWORD})
            self.assertEqual(started.headers['cache-control'], 'no-store')
            state = parse_qs(urlsplit(started.json()['authorization_url']).query)['state'][0]
            callback = await client.get('/api/github/oauth/callback', params={'code': 'synthetic-code', 'state': state})
            self.assertEqual((callback.status_code, callback.headers['location']), (303, '/account?github=connected#github'))
            self.assertEqual(callback.headers['referrer-policy'], 'no-referrer')
            status = (await client.get('/api/github/connection')).json()
            self.assertEqual((status['connected'], status['login']), (True, 'octo-dev'))
            repos = await client.get('/api/github/repositories')
            self.assertEqual([r['full_name'] for r in repos.json()], ['octo-dev/private-app'])
            for response in (started, callback, repos):
                self.assertNotIn(ACCESS, response.text + str(response.headers))
            reflected = await client.get('/api/github/oauth/callback', params={'state': 'x' * 30, 'error': '<script>alert(1)</script>'})
            self.assertEqual(reflected.headers['location'], '/account?github=invalid#github')
            gone = await client.post('/api/github/connection/disconnect', headers={'X-CSRF-Token': csrf}, json={'current_password': PASSWORD})
            self.assertEqual(gone.json()['revoked_on_github'], True)
            self.assertFalse((await client.get('/api/github/connection')).json()['connected'])

    async def test_cross_site_callback_without_session_never_connects(self):
        async with self.client() as client:
            csrf = await self.sign_in(client, 'member@example.com')
            started = await client.post('/api/github/oauth/start', headers={'X-CSRF-Token': csrf}, json={'current_password': PASSWORD})
            state = parse_qs(urlsplit(started.json()['authorization_url']).query)['state'][0]
        async with self.client() as anonymous:  # Different browser: no session cookie.
            response = await anonymous.get('/api/github/oauth/callback', params={'code': 'c', 'state': state})
        self.assertEqual(response.headers['location'], '/account?github=session#github')
        self.assertEqual(self.count(GitHubConnection), 0)


if __name__ == '__main__':
    unittest.main()


# ---------------------------------------------------------------- migration 0008
EXISTING = ('users', 'user_sessions', 'password_reset_tokens', 'login_throttles', 'auth_events', 'reviews', 'findings',
            'reviewed_files', 'static_analysis_runs', 'static_findings', 'static_analyzed_files', 'developer_policies', 'usage_reservations')
NEW = ('email_verifications', 'github_connections', 'github_oauth_states', 'session_devices')


def load_migration():
    import importlib.util
    path = Path(__file__).resolve().parents[1] / 'alembic/versions/0008_account_integrations.py'
    spec = importlib.util.spec_from_file_location('migration8', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AdditiveMigrationTests(FeatureFixture, unittest.TestCase):
    """0008 only adds tables: every existing row is byte-for-byte unchanged, and downgrade removes only them."""

    def snapshot(self, connection):
        return {name: connection.execute(text(f'SELECT * FROM {name} ORDER BY 1')).all() for name in EXISTING}

    def test_upgrade_and_downgrade_touch_only_new_tables(self):
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        from sqlalchemy import inspect
        migration = load_migration()
        self.assertEqual((migration.revision, migration.down_revision), ('0008_account_integrations', '0007_developer_quotas'))
        self.account('member@example.com')
        self.service.login('member@example.com', PASSWORD, 'c')
        with self.engine.begin() as connection:
            for name in NEW:
                connection.execute(text(f'DROP TABLE {name}'))
            before = self.snapshot(connection)
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
            self.assertTrue(set(NEW) <= set(inspect(connection).get_table_names()))
            self.assertEqual(self.snapshot(connection), before)
            for name in NEW:
                self.assertEqual(connection.execute(text(f'SELECT count(*) FROM {name}')).scalar(), 0)  # No backfill.
            with Operations.context(MigrationContext.configure(connection)):
                migration.downgrade()
            self.assertFalse(set(NEW) & set(inspect(connection).get_table_names()))
            self.assertEqual(self.snapshot(connection), before)


@unittest.skipUnless(os.environ.get('AUTH_MIGRATION_TEST_PG_URL'), 'Set AUTH_MIGRATION_TEST_PG_URL to a disposable PostgreSQL database.')
class PostgreSQLAccountMigrationTests(unittest.TestCase):
    """The real Alembic chain on PostgreSQL: 0007 -> 0008 -> 0007 -> 0008 with populated data."""

    def setUp(self):
        from sqlalchemy import create_engine
        from test_auth_migrations import MigrationScenario
        self.engine = create_engine(os.environ['AUTH_MIGRATION_TEST_PG_URL'], hide_parameters=True)
        self.addCleanup(self.engine.dispose)
        with self.engine.connect() as connection:
            name, port = connection.execute(text('SELECT current_database(), inet_server_port()')).one()
        if name == 'pr_review_assistant' or port == 5433:
            raise unittest.SkipTest('Refusing to run destructive migration checks against the application database.')
        with self.engine.begin() as connection:
            connection.execute(text('DROP SCHEMA public CASCADE'))
            connection.execute(text('CREATE SCHEMA public'))
        self.scenario = MigrationScenario(self, self.engine)

    def fingerprint(self):
        with self.engine.connect() as connection:
            return {name: connection.execute(text(f"SELECT count(*), md5(coalesce(string_agg(t::text, E'\\n' ORDER BY t::text), '')) FROM {name} t")).one()
                    for name in EXISTING}

    def test_populated_upgrade_downgrade_round_trip(self):
        from contextlib import contextmanager
        from sqlalchemy.orm import sessionmaker
        from auth_service import AuthService
        self.scenario.upgrade('0007_developer_quotas')
        with self.engine.begin() as connection:
            user = connection.execute(text(
                "INSERT INTO users (email, display_name, password_hash, role, status, created_at, updated_at, password_changed_at) "
                "VALUES ('owner@example.com', 'Owner', 'synthetic-hash', 'admin', 'active', now(), now(), now()) RETURNING id")).scalar_one()
            for index in range(3):
                connection.execute(text(
                    "INSERT INTO reviews (id, user_id, pr_url, repository_owner, repository_name, pr_number, provider, model_identifier, summary, "
                    "status, files_analyzed, diff_characters_analyzed, is_partial, created_at) VALUES (gen_random_uuid(), :u, :url, 'o', 'r', :n, "
                    "'OpenAI', 'synthetic-model', 'Synthetic', 'completed', 1, 10, false, now())"),
                    {'u': user, 'url': f'https://github.com/o/r/pull/{index + 1}', 'n': index + 1})
            connection.execute(text(
                "INSERT INTO usage_reservations (user_id, request_key, month, provider, model, payload_hash, hold_usd, input_bound, output_cap, "
                "state, pricing_json, created_at) VALUES (:u, 'synthetic-key', '2026-11', 'openai', 'gpt-6-luna', :h, 0.0038665, 12466, 1500, "
                "'uncertain', '{}', now())"), {'u': user, 'h': 'a' * 64})
        before = self.fingerprint()
        self.scenario.upgrade('0008_account_integrations')
        self.assertEqual(self.scenario.revision(), '0008_account_integrations')
        self.assertEqual(self.fingerprint(), before)
        factory = sessionmaker(bind=self.engine, expire_on_commit=False)

        @contextmanager
        def sessions():
            with factory() as session:
                yield session
        service = AuthService(sessions=sessions, verify_target=lambda connection: None)
        service.check_ready()
        self.assertTrue(service.verification_enabled())
        notice = service.register('new@example.com', 'New', PASSWORD, 'pg-client')
        self.assertEqual(service.verify_email(notice.token, 'pg-client').status, 'verified')
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM users WHERE email = 'new@example.com'"))  # Cascades to its verification row.
            connection.execute(text('DELETE FROM login_throttles'))
            connection.execute(text("DELETE FROM auth_events WHERE user_id IS NULL OR event LIKE 'registration%' OR event LIKE 'email%'"))
            self.assertEqual(connection.execute(text('SELECT count(*) FROM email_verifications')).scalar(), 0)
        self.assertEqual(self.fingerprint(), before)
        self.scenario.downgrade('0007_developer_quotas')
        self.assertEqual(self.fingerprint(), before)
        with self.engine.connect() as connection:
            remaining = connection.execute(text("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' "
                                                "AND table_name IN ('email_verifications', 'github_connections', 'github_oauth_states', 'session_devices')")).scalar()
        self.assertEqual(remaining, 0)
        self.scenario.upgrade('0008_account_integrations')
        self.assertEqual(self.fingerprint(), before)
