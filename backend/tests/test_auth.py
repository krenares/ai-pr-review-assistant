"""Authentication, session, CSRF, throttling, administration and cross-user isolation.

Uses a disposable SQLite database and synthetic accounts only. No network, provider,
GitHub or scanner call is made; upstream-dependent routes must be refused before work.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from auth_models import LoginThrottle, PasswordResetToken, User, UserSession
from auth_routes import SESSION_COOKIE
from auth_service import AuthError, AuthService, digest, get_auth_service
from database import DatabaseError
from models import Base, Finding, Review, ReviewedFile
from static_models import StaticAnalysisRun, StaticFindingRecord

ORIGIN = 'http://127.0.0.1:5173'
PASSWORD = 'synthetic-Passphrase-1234'


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **delta):
        self.now += timedelta(**delta)


class AuthFixture:
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        event.listen(self.engine, 'connect', lambda connection, _: connection.execute('PRAGMA foreign_keys=ON'))
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)'))
            connection.execute(text("INSERT INTO alembic_version VALUES ('0006_require_ownership')"))
        self.addCleanup(self.engine.dispose)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.clock = Clock()
        self.service = self.make_service()

    def make_service(self):
        @contextmanager
        def sessions():  # Same sanitizing contract as database.session_scope.
            try:
                with self.factory() as session:
                    yield session
            except SQLAlchemyError:
                raise DatabaseError('Database operation failed; check local database availability.') from None
        return AuthService(sessions=sessions, clock=self.clock, verify_target=lambda connection: None)

    def account(self, email, *, role='user', status='active', password=PASSWORD):
        self.service.register(email, email.split('@')[0].title(), password, f'register-{uuid4()}')
        with self.factory() as session:
            user = session.scalar(select(User).where(User.email == email))
            user.role, user.status = role, status
            session.commit()
            return user.id

    def count(self, model, *where):
        with self.factory() as session:
            return len(session.scalars(select(model).where(*where)).all())


class AuthServiceTests(AuthFixture, unittest.TestCase):
    def test_registration_is_pending_hashed_and_indistinguishable_for_duplicates(self):
        self.service.register('New@Example.com', 'New Person', PASSWORD, '10.0.0.1')
        self.service.register('new@example.com', 'Impostor', PASSWORD + 'x', '10.0.0.2')
        with self.factory() as session:
            users = session.scalars(select(User)).all()
        self.assertEqual(len(users), 1)
        self.assertEqual((users[0].email, users[0].status, users[0].role, users[0].display_name), ('new@example.com', 'pending', 'user', 'New Person'))
        self.assertTrue(users[0].password_hash.startswith('$argon2id$'))
        self.assertNotIn(PASSWORD, users[0].password_hash)

    def test_password_and_input_policies(self):
        for bad in ('short', 'a' * 129, 'password1234', 'aaaaaaaaaaaaaaaa', 'aaaa\x00bbbbbbbbbb'):
            with self.assertRaises(AuthError):
                self.service.register('policy@example.com', 'Policy', bad, '10.0.0.3')
        for email in ('not-an-email', 'a@b', 'x' * 250 + '@example.com'):
            with self.assertRaises(AuthError):
                self.service.register(email, 'Policy', PASSWORD, '10.0.0.3')
        self.assertEqual(self.count(User), 0)

    def test_pending_rejected_and_deactivated_accounts_cannot_sign_in(self):
        for status, message in (('pending', 'awaiting administrator approval'), ('rejected', 'not active'), ('deactivated', 'not active')):
            self.account(f'{status}@example.com', status=status)
            with self.assertRaises(AuthError) as blocked:
                self.service.login(f'{status}@example.com', PASSWORD, '10.0.0.4')
            self.assertEqual(blocked.exception.status, 403)
            self.assertIn(message, blocked.exception.message)
        self.assertEqual(self.count(UserSession), 0)

    def test_wrong_password_and_unknown_account_share_one_generic_error(self):
        self.account('known@example.com')
        errors = []
        for email, password in (('known@example.com', 'wrong-password-123'), ('unknown@example.com', PASSWORD), ('bad', PASSWORD)):
            with self.assertRaises(AuthError) as failure:
                self.service.login(email, password, '10.0.0.5')
            errors.append((failure.exception.status, failure.exception.message))
        self.assertEqual(set(errors), {(401, 'Invalid email or password.')})

    def test_session_tokens_are_random_and_stored_only_as_hashes(self):
        self.account('member@example.com')
        first = self.service.login('member@example.com', PASSWORD, '10.0.0.6')
        second = self.service.login('member@example.com', PASSWORD, '10.0.0.6')
        self.assertNotEqual(first.token, second.token)
        self.assertGreaterEqual(len(first.token), 43)
        with self.factory() as session:
            hashes = session.scalars(select(UserSession.token_hash)).all()
        self.assertEqual(set(hashes), {digest(first.token), digest(second.token)})
        self.assertNotIn(first.token, hashes)
        self.assertEqual(self.service.resolve(first.token).user.email, 'member@example.com')
        self.assertIsNone(self.service.resolve('forged-token-value'))

    def test_account_lockout_is_persistent_across_service_restarts_and_expires(self):
        self.account('locked@example.com')
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.service.login('locked@example.com', 'wrong-password-123', '10.0.0.7')
        restarted = self.make_service()
        with self.assertRaises(AuthError) as locked:
            restarted.login('locked@example.com', PASSWORD, '10.0.0.8')
        self.assertEqual(locked.exception.status, 429)
        with self.factory() as session:
            keys = session.scalars(select(LoginThrottle.key_hash)).all()
        self.assertNotIn('locked@example.com', ' '.join(keys))
        self.clock.advance(minutes=16)
        self.assertEqual(restarted.login('locked@example.com', PASSWORD, '10.0.0.8').principal.user.email, 'locked@example.com')
        # Success clears the account counter.
        with self.assertRaises(AuthError) as again:
            restarted.login('locked@example.com', 'wrong-password-123', '10.0.0.8')
        self.assertEqual(again.exception.status, 401)

    def test_client_throttle_blocks_credential_spraying(self):
        for index in range(100):
            with self.assertRaises(AuthError):
                self.service.login(f'spray{index}@example.com', PASSWORD, '10.9.9.9')
        self.account('victim@example.com')
        with self.assertRaises(AuthError) as limited:
            self.service.login('victim@example.com', PASSWORD, '10.9.9.9')
        self.assertEqual(limited.exception.status, 429)
        self.assertEqual(self.service.login('victim@example.com', PASSWORD, '10.1.1.1').principal.user.email, 'victim@example.com')

    def test_idle_and_absolute_session_expiry(self):
        self.account('expiry@example.com')
        idle = self.service.login('expiry@example.com', PASSWORD, '10.0.0.9').token
        self.clock.advance(hours=7, minutes=59)
        self.assertIsNotNone(self.service.resolve(idle))
        self.clock.advance(hours=8, minutes=1)
        self.assertIsNone(self.service.resolve(idle))
        active = self.service.login('expiry@example.com', PASSWORD, '10.0.0.9').token
        for _ in range(23):  # Activity every 7 hours never extends past the 7-day cap.
            self.clock.advance(hours=7)
            self.assertIsNotNone(self.service.resolve(active))
        self.clock.advance(hours=7)
        self.assertIsNone(self.service.resolve(active))

    def test_logout_revokes_only_that_session(self):
        self.account('logout@example.com')
        one = self.service.login('logout@example.com', PASSWORD, '10.0.1.1').token
        two = self.service.login('logout@example.com', PASSWORD, '10.0.1.1').token
        self.service.logout(one)
        self.assertIsNone(self.service.resolve(one))
        self.assertIsNotNone(self.service.resolve(two))

    def test_password_change_requires_current_password_and_rotates_all_sessions(self):
        self.account('rotate@example.com')
        current = self.service.login('rotate@example.com', PASSWORD, '10.0.2.1')
        other = self.service.login('rotate@example.com', PASSWORD, '10.0.2.2')
        with self.assertRaises(AuthError):
            self.service.change_password(current.principal, 'incorrect-password-1', 'Brand-new-passphrase-9', '10.0.2.1')
        rotated = self.service.change_password(current.principal, PASSWORD, 'Brand-new-passphrase-9', '10.0.2.1')
        self.assertIsNone(self.service.resolve(current.token))
        self.assertIsNone(self.service.resolve(other.token))
        self.assertIsNotNone(self.service.resolve(rotated.token))
        with self.assertRaises(AuthError):
            self.service.login('rotate@example.com', PASSWORD, '10.0.2.3')
        self.assertIsNotNone(self.service.login('rotate@example.com', 'Brand-new-passphrase-9', '10.0.2.3'))

    def test_revoke_other_sessions_keeps_the_current_one(self):
        self.account('others@example.com')
        keep = self.service.login('others@example.com', PASSWORD, '10.0.3.1')
        drop = self.service.login('others@example.com', PASSWORD, '10.0.3.1')
        self.assertEqual(self.service.revoke_other_sessions(keep.principal), 1)
        self.assertIsNotNone(self.service.resolve(keep.token))
        self.assertIsNone(self.service.resolve(drop.token))
        self.assertEqual([item.current for item in self.service.sessions_for(keep.principal)], [True])

    def test_admin_approval_workflow_and_guards(self):
        self.account('admin@example.com', role='admin')
        admin = self.service.login('admin@example.com', PASSWORD, '10.0.4.1').principal
        self.service.register('applicant@example.com', 'Applicant', PASSWORD, '10.0.4.2')
        applicant = next(a for a in self.service.list_accounts(admin) if a.email == 'applicant@example.com')
        self.assertEqual(self.service.list_accounts(admin)[0].status, 'pending')
        self.assertEqual(self.service.set_status(admin, applicant.id, 'approve').status, 'active')
        session = self.service.login('applicant@example.com', PASSWORD, '10.0.4.2')
        self.assertEqual(self.service.set_status(admin, applicant.id, 'deactivate').status, 'deactivated')
        self.assertIsNone(self.service.resolve(session.token))
        with self.assertRaises(AuthError):
            self.service.set_status(admin, applicant.id, 'reject')  # Only pending accounts can be rejected.
        self.assertEqual(self.service.set_status(admin, applicant.id, 'reactivate').status, 'active')
        for action in ('deactivate', 'approve'):
            with self.assertRaises(AuthError) as own:
                self.service.set_status(admin, admin.id, action)
            self.assertEqual(own.exception.status, 409)
        with self.assertRaises(AuthError):
            self.service.set_role(admin, admin.id, 'user')
        with self.assertRaises(AuthError):
            self.service.set_status(admin, uuid4(), 'approve')

    def test_role_change_signs_the_account_out(self):
        self.account('admin@example.com', role='admin')
        admin = self.service.login('admin@example.com', PASSWORD, '10.0.5.1').principal
        member = self.account('promote@example.com')
        token = self.service.login('promote@example.com', PASSWORD, '10.0.5.2').token
        self.assertEqual(self.service.set_role(admin, member, 'admin').role, 'admin')
        self.assertIsNone(self.service.resolve(token))
        promoted = self.service.login('promote@example.com', PASSWORD, '10.0.5.2').principal
        # Administrators can manage each other but never their own role or status.
        self.service.set_role(promoted, admin.id, 'user')
        with self.assertRaises(AuthError):
            self.service.set_status(promoted, promoted.id, 'deactivate')

    def test_deactivated_administrator_loses_access_and_one_admin_remains(self):
        self.account('first@example.com', role='admin')
        second = self.account('second@example.com', role='admin')
        first_admin = self.service.login('first@example.com', PASSWORD, '10.0.6.1').principal
        token = self.service.login('second@example.com', PASSWORD, '10.0.6.2').token
        self.service.set_status(first_admin, second, 'deactivate')
        self.assertIsNone(self.service.resolve(token))
        self.assertEqual(self.service.status_report()['active_admins'], 1)
        with self.assertRaises(AuthError):
            self.service.login('second@example.com', PASSWORD, '10.0.6.2')

    def test_admin_issued_reset_is_single_use_expiring_and_revokes_sessions(self):
        self.account('admin@example.com', role='admin')
        admin = self.service.login('admin@example.com', PASSWORD, '10.0.7.1').principal
        member = self.account('reset@example.com')
        live = self.service.login('reset@example.com', PASSWORD, '10.0.7.2').token
        older = self.service.issue_reset(member, admin.id)
        issued = self.service.issue_reset(member, admin.id)
        with self.factory() as session:
            stored = session.scalars(select(PasswordResetToken.token_hash)).all()
        self.assertNotIn(issued.token, stored)
        with self.assertRaises(AuthError):
            self.service.confirm_reset(older.token, 'Reset-passphrase-2026', '10.0.7.3')  # Superseded.
        self.service.confirm_reset(issued.token, 'Reset-passphrase-2026', '10.0.7.3')
        self.assertIsNone(self.service.resolve(live))
        with self.assertRaises(AuthError):
            self.service.confirm_reset(issued.token, 'Another-passphrase-2026', '10.0.7.3')
        self.assertIsNotNone(self.service.login('reset@example.com', 'Reset-passphrase-2026', '10.0.7.3'))
        expired = self.service.issue_reset(member, admin.id)
        self.clock.advance(minutes=31)
        with self.assertRaises(AuthError):
            self.service.confirm_reset(expired.token, 'Expired-passphrase-2026', '10.0.7.3')
        with self.assertRaises(AuthError):
            self.service.issue_reset(self.account('pending@example.com', status='pending'), admin.id)


class ApiFixture(AuthFixture):
    def setUp(self):
        super().setUp()
        for target, value in (('database.get_engine', lambda: self.engine),
                              ('review_persistence_service.verify_database_target', lambda connection: None),
                              ('static_persistence_service.verify_database_target', lambda connection: None)):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        main.app.dependency_overrides[get_auth_service] = lambda: self.service
        self.addCleanup(main.app.dependency_overrides.pop, get_auth_service, None)
        self.env = patch.dict(os.environ, {'PYTHON_DOTENV_DISABLED': '1', 'EMAIL_DELIVERY': 'disabled'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def client(self):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://testserver',
                                 headers={'Origin': ORIGIN})

    async def sign_in(self, client, email):
        response = await client.post('/api/auth/login', json={'email': email, 'password': PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        client.cookies.set(SESSION_COOKIE, response.cookies[SESSION_COOKIE])
        return response.json()['csrf_token']

    def seed_history(self, owner, repository='owner/project', pr_number=1):
        owner_name, name = repository.split('/')
        with self.factory() as session:
            review = Review(user_id=owner, pr_url=f'https://github.com/{repository}/pull/{pr_number}', repository_owner=owner_name,
                            repository_name=name, pr_number=pr_number, provider='OpenAI', model_identifier='synthetic-model',
                            summary=f'Private summary for {owner}', status='completed', files_analyzed=1, diff_characters_analyzed=10,
                            findings=[Finding(file_path='app.py', severity='High', category='Bug', title='Private finding',
                                              explanation='Synthetic.', recommendation='Synthetic.')],
                            reviewed_files=[ReviewedFile(file_path='app.py', analyzed=True)])
            sha = 'a' * 40
            run = StaticAnalysisRun(user_id=owner, pr_url=f'https://github.com/{repository}/pull/{pr_number}', repository_owner=owner_name,
                                    repository_name=name, pr_number=pr_number, head_repository=repository, head_sha=sha, base_sha=sha,
                                    baseline_sha=sha, baseline_status='available', engine='Semgrep CE', engine_version='synthetic',
                                    rules_version='synthetic', rules_sha256='b' * 64, status='completed', changed_files=1,
                                    files_not_retrieved=0, warnings=[], disclaimer='Synthetic.',
                                    findings=[StaticFindingRecord(revision_side='head', analysis_revision=sha, rule_id='synthetic.rule',
                                        file_path='app.py', start_line=1, end_line=1, start_column=1, end_column=2,
                                        normalized_severity='High', message='Private rule finding', coverage_status='complete_file',
                                        attribution='not_assessed')])
            session.add_all([review, run])
            session.commit()
            return review.id, run.id


class SessionApiTests(ApiFixture, unittest.IsolatedAsyncioTestCase):
    async def test_login_sets_hardened_cookie_and_session_returns_csrf_token(self):
        self.account('cookie@example.com')
        async with self.client() as client:
            response = await client.post('/api/auth/login', json={'email': 'cookie@example.com', 'password': PASSWORD})
            cookie = response.headers['set-cookie']
            self.assertEqual(response.status_code, 200)
            for attribute in ('HttpOnly', 'SameSite=lax', 'Path=/', 'Secure', 'Max-Age=604800'):
                self.assertIn(attribute.lower(), cookie.lower())
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertNotIn('password', response.text.lower())
            client.cookies.set(SESSION_COOKIE, response.cookies[SESSION_COOKIE])
            session = await client.get('/api/auth/session')
            self.assertEqual(session.json()['user']['email'], 'cookie@example.com')
            self.assertEqual(session.json()['csrf_token'], response.json()['csrf_token'])

    async def test_secure_cookie_can_only_be_disabled_explicitly(self):
        self.account('local@example.com')
        with patch.dict(os.environ, {'SESSION_COOKIE_SECURE': 'false'}):
            async with self.client() as client:
                response = await client.post('/api/auth/login', json={'email': 'local@example.com', 'password': PASSWORD})
        self.assertNotIn('secure', response.headers['set-cookie'].lower())

    async def test_mutations_require_the_session_csrf_token(self):
        self.account('csrf@example.com')
        async with self.client() as client:
            token = await self.sign_in(client, 'csrf@example.com')
            for headers in ({}, {'X-CSRF-Token': 'wrong'}, {'X-CSRF-Token': 'caf\u00e9'.encode('latin-1')}):
                response = await client.post('/api/account/profile', json={'display_name': 'Changed'}, headers=headers)
                self.assertEqual(response.status_code, 403)
            accepted = await client.post('/api/account/profile', json={'display_name': 'Changed'}, headers={'X-CSRF-Token': token})
            self.assertEqual(accepted.json()['display_name'], 'Changed')

    async def test_foreign_origin_is_refused_before_any_handler(self):
        self.account('origin@example.com')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://testserver') as client:
            for headers in ({'Origin': 'https://attacker.example'}, {'Referer': 'https://attacker.example/page'}):
                response = await client.post('/api/auth/login', json={'email': 'origin@example.com', 'password': PASSWORD}, headers=headers)
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.count(UserSession), 0)

    async def test_logout_revokes_server_session_and_clears_cookie(self):
        self.account('bye@example.com')
        async with self.client() as client:
            token = await self.sign_in(client, 'bye@example.com')
            self.assertEqual((await client.post('/api/auth/logout')).status_code, 403)  # CSRF still required.
            response = await client.post('/api/auth/logout', headers={'X-CSRF-Token': token})
            self.assertEqual(response.status_code, 204)
            self.assertIn('max-age=0', response.headers['set-cookie'].lower())
            self.assertEqual((await client.get('/api/auth/session')).status_code, 401)
        self.assertEqual(self.count(UserSession, UserSession.revoked_at.is_(None)), 0)

    async def test_registration_response_is_uniform_and_never_signs_in(self):
        self.account('taken@example.com')
        async with self.client() as client:
            responses = [await client.post('/api/auth/register', json={'email': email, 'display_name': 'Person', 'password': PASSWORD})
                         for email in ('taken@example.com', 'fresh@example.com')]
        self.assertEqual({r.status_code for r in responses}, {202})
        self.assertEqual(responses[0].json(), responses[1].json())
        self.assertTrue(all('set-cookie' not in r.headers for r in responses))
        response = await self.client().post('/api/auth/register', json={'email': 'x@example.com', 'display_name': 'X', 'password': PASSWORD, 'role': 'admin'})
        self.assertEqual(response.status_code, 422)

    async def test_password_reset_confirmation_endpoint(self):
        member = self.account('api-reset@example.com')
        issued = self.service.issue_reset(member, None)
        async with self.client() as client:
            done = await client.post('/api/auth/password-reset/confirm', json={'token': issued.token, 'password': 'Fresh-passphrase-2026'})
            reused = await client.post('/api/auth/password-reset/confirm', json={'token': issued.token, 'password': 'Fresh-passphrase-2027'})
        self.assertEqual((done.status_code, reused.status_code), (200, 400))

    async def test_missing_schema_fails_closed_without_details(self):
        with self.engine.begin() as connection:
            connection.execute(text('DROP TABLE user_sessions'))
        async with self.client() as client:
            client.cookies.set(SESSION_COOKIE, 'x' * 43)
            response = await client.get('/api/reviews')
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('user_sessions', response.text)


class AuthorizationAndIsolationTests(ApiFixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.admin = self.account('admin@example.com', role='admin')
        self.alice = self.account('alice@example.com')
        self.bob = self.account('bob@example.com')
        self.alice_review, self.alice_scan = self.seed_history(self.alice, 'alice/private', 7)
        self.bob_review, self.bob_scan = self.seed_history(self.bob, 'bob/private', 9)
        self.admin_review, self.admin_scan = self.seed_history(self.admin, 'admin/history', 1)

    async def test_unauthenticated_requests_are_refused_for_every_protected_route(self):
        async with self.client() as client:
            routes = [('GET', '/api/dashboard'), ('GET', '/api/reviews'), ('GET', f'/api/reviews/{self.alice_review}'),
                      ('GET', '/api/reviews/comparison?repository=alice/private&pr_number=7'),
                      ('GET', '/api/quality-assessment?repository=alice/private&pr_number=7'),
                      ('GET', '/api/static-analyses'), ('GET', f'/api/static-analyses/{self.alice_scan}'),
                      ('GET', '/api/models'), ('GET', '/api/analysis-readiness'), ('GET', '/api/account/sessions'),
                      ('GET', '/api/admin/users'), ('POST', '/api/reviews/analyze'), ('POST', '/api/static-analyses'),
                      ('POST', '/api/pull-requests/fetch'), ('POST', f'/api/reviews/{self.alice_review}/github-comments/prepare')]
            for method, path in routes:
                response = await client.request(method, path, json={'url': 'https://github.com/a/b/pull/1', 'provider': 'openai'})
                self.assertEqual(response.status_code, 401, (method, path))
            self.assertEqual((await client.get('/health')).status_code, 200)

    async def test_each_user_sees_only_their_own_reviews_scans_and_dashboard(self):
        async with self.client() as client:
            await self.sign_in(client, 'alice@example.com')
            reviews = (await client.get('/api/reviews')).json()
            self.assertEqual([item['id'] for item in reviews['items']], [str(self.alice_review)])
            self.assertEqual(reviews['total'], 1)
            scans = (await client.get('/api/static-analyses')).json()
            self.assertEqual([item['id'] for item in scans['items']], [str(self.alice_scan)])
            dashboard = (await client.get('/api/dashboard')).json()
            self.assertEqual((dashboard['total_saved_reviews'], dashboard['total_saved_ai_findings']), (1, 1))
            self.assertEqual([item['id'] for item in dashboard['recent_reviews']], [str(self.alice_review)])
            self.assertEqual((await client.get(f'/api/reviews/{self.alice_review}')).status_code, 200)
            for path in (f'/api/reviews/{self.bob_review}', f'/api/static-analyses/{self.bob_scan}',
                         f'/api/reviews/{self.admin_review}', f'/api/static-analyses/{self.admin_scan}'):
                response = await client.get(path)
                self.assertEqual(response.status_code, 404, path)
                self.assertNotIn('Private', response.text)

    async def test_comparison_and_assessment_never_select_another_users_records(self):
        self.seed_history(self.bob, 'alice/private', 7)  # Bob saves newer results for Alice's PR.
        async with self.client() as client:
            await self.sign_in(client, 'alice@example.com')
            comparison = (await client.get('/api/reviews/comparison?repository=alice/private&pr_number=7')).json()
            self.assertEqual(comparison['providers'][0]['review']['review_id'], str(self.alice_review))
            assessment = (await client.get('/api/quality-assessment?repository=alice/private&pr_number=7')).json()
            self.assertEqual(assessment['static_analysis']['scan']['id'], str(self.alice_scan))
            self.assertEqual((await client.get('/api/reviews/comparison?repository=bob/private&pr_number=9')).status_code, 404)
            empty = (await client.get('/api/quality-assessment?repository=bob/private&pr_number=9')).json()
            self.assertEqual((empty['status'], empty['static_analysis']['scan']), ('empty', None))

    async def test_administrator_manages_accounts_but_cannot_read_private_records(self):
        async with self.client() as client:
            await self.sign_in(client, 'admin@example.com')
            accounts = await client.get('/api/admin/users')
            self.assertEqual(accounts.status_code, 200)
            self.assertNotIn('Private', accounts.text)
            self.assertNotIn('password', accounts.text.lower())
            self.assertEqual([item['id'] for item in (await client.get('/api/reviews')).json()['items']], [str(self.admin_review)])
            for path in (f'/api/reviews/{self.alice_review}', f'/api/static-analyses/{self.bob_scan}'):
                self.assertEqual((await client.get(path)).status_code, 404)

    async def test_paid_github_and_admin_routes_are_refused_for_regular_users_before_any_work(self):
        async with self.client() as client:
            token = await self.sign_in(client, 'alice@example.com')
            headers = {'X-CSRF-Token': token}
            with patch('main.GitHubService') as github, patch('main.get_static_service') as scanner, \
                 patch('github_comments.CommentService.prepare') as prepare:
                for method, path, body in (
                    ('POST', '/api/reviews/analyze', {'url': 'https://github.com/a/b/pull/1', 'provider': 'openai'}),
                    ('POST', '/api/static-analyses', {'url': 'https://github.com/a/b/pull/1'}),
                    ('POST', '/api/pull-requests/fetch', {'url': 'https://github.com/a/b/pull/1'}),
                    ('GET', '/api/models', None), ('GET', '/api/analysis-readiness', None), ('GET', '/api/admin/users', None),
                    ('POST', f'/api/admin/users/{self.bob}/approve', None),
                    ('POST', f'/api/admin/users/{self.bob}/password-reset', None),
                    ('POST', f'/api/reviews/{self.alice_review}/github-comments/prepare', None),
                ):
                    response = await client.request(method, path, json=body, headers=headers)
                    self.assertEqual(response.status_code, 403, path)
            github.assert_not_called(); scanner.assert_not_called(); prepare.assert_not_called()

    async def test_admin_comment_preparation_is_limited_to_own_reviews(self):
        async with self.client() as client:
            token = await self.sign_in(client, 'admin@example.com')
            with patch('github_comments.CommentService.prepare') as prepare:
                response = await client.post(f'/api/reviews/{self.alice_review}/github-comments/prepare', headers={'X-CSRF-Token': token})
                self.assertEqual(response.status_code, 404)
                prepare.assert_not_called()
                for action in ('preview', 'publish'):
                    response = await client.post(f'/api/reviews/{self.bob_review}/github-comments/{action}',
                                                 headers={'X-CSRF-Token': token},
                                                 json={'draft_id': 'a' * 32, 'selections': []} if action == 'preview' else
                                                 {'preview_id': 'a' * 32, 'confirmation': 'x', 'acknowledged': True})
                    self.assertIn(response.status_code, (404, 422), action)

    async def test_admin_account_routes_and_reset_issuance(self):
        self.service.register('applicant@example.com', 'Applicant', PASSWORD, '10.2.2.2')
        async with self.client() as client:
            token = await self.sign_in(client, 'admin@example.com')
            headers = {'X-CSRF-Token': token}
            pending = next(a for a in (await client.get('/api/admin/users')).json() if a['email'] == 'applicant@example.com')
            self.assertEqual(pending['status'], 'pending')
            approved = await client.post(f"/api/admin/users/{pending['id']}/approve", headers=headers)
            self.assertEqual(approved.json()['status'], 'active')
            self.assertEqual((await client.post(f"/api/admin/users/{pending['id']}/role", json={'role': 'admin'}, headers=headers)).json()['role'], 'admin')
            reset = await client.post(f"/api/admin/users/{self.alice}/password-reset", headers=headers)
            self.assertEqual(reset.status_code, 200)
            self.assertEqual(reset.headers['cache-control'], 'no-store')
            self.assertGreaterEqual(len(reset.json()['reset_token']), 43)
            self.assertEqual((await client.post(f'/api/admin/users/{uuid4()}/approve', headers=headers)).status_code, 404)
            self.assertEqual((await client.post(f"/api/admin/users/{pending['id']}/bogus", headers=headers)).status_code, 422)

    async def test_admin_summary_counts_real_accounts_and_is_admin_only(self):
        self.service.register('pending@example.com', 'Pending Person', PASSWORD, '10.3.3.3')
        self.account('gone@example.com', status='deactivated')
        self.account('no@example.com', status='rejected')
        async with self.client() as anonymous:
            self.assertEqual((await anonymous.get('/api/admin/summary')).status_code, 401)
        async with self.client() as member:
            await self.sign_in(member, 'alice@example.com')
            self.assertEqual((await member.get('/api/admin/summary')).status_code, 403)
        async with self.client() as client:
            await self.sign_in(client, 'admin@example.com')
            response = await client.get('/api/admin/summary')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(response.json(), {'total': 6, 'active': 3, 'pending': 1, 'deactivated': 1, 'rejected': 1,
                                           'active_admins': 1, 'signed_in_last_7_days': 2})
        self.assertNotRegex(response.text, r'@|Private|password')

    async def test_admin_summary_recent_sign_ins_use_a_seven_day_window(self):
        async with self.client() as client:
            await self.sign_in(client, 'alice@example.com')
        self.clock.advance(days=8)
        async with self.client() as client:
            await self.sign_in(client, 'admin@example.com')
            summary = (await client.get('/api/admin/summary')).json()
        self.assertEqual(summary['signed_in_last_7_days'], 1)

    async def test_deactivation_takes_effect_on_the_next_request(self):
        async with self.client() as alice_client, self.client() as admin_client:
            await self.sign_in(alice_client, 'alice@example.com')
            self.assertEqual((await alice_client.get('/api/reviews')).status_code, 200)
            token = await self.sign_in(admin_client, 'admin@example.com')
            await admin_client.post(f'/api/admin/users/{self.alice}/deactivate', headers={'X-CSRF-Token': token})
            self.assertEqual((await alice_client.get('/api/reviews')).status_code, 401)


if __name__ == '__main__':
    unittest.main()
