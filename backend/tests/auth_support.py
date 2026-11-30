"""Shared synthetic identities for ownership-scoped tests. No real accounts or secrets."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import text

from auth_routes import current_principal
from auth_service import AccountView, Principal

OWNER = UUID('00000000-0000-4000-8000-0000000000a1')
OTHER = UUID('00000000-0000-4000-8000-0000000000b2')


def principal(user_id: UUID = OWNER, role: str = 'admin') -> Principal:
    account = AccountView(id=user_id, email=f'{user_id.hex[-4:]}@example.com', display_name='Synthetic user',
                          role=role, status='active', created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    return Principal(account, uuid4(), 'c' * 43)


def sign_in(test, app=None, user_id: UUID = OWNER, role: str = 'admin') -> Principal:
    """Authenticate HTTP tests as a synthetic principal (session/CSRF are covered in test_auth)."""
    if app is None:
        import main
        app = main.app
    from unittest.mock import patch
    from review_pricing import resolve_price, CATALOG
    import json
    from datetime import timedelta
    fixed=datetime.fromisoformat(json.loads(CATALOG.read_text())['checked_at'])+timedelta(seconds=1)
    price_patch=patch('main.resolve_price',lambda provider,model:resolve_price(provider,model,fixed))
    price_patch.start();test.addCleanup(price_patch.stop)
    signed_in = principal(user_id, role)
    app.dependency_overrides[current_principal] = lambda: signed_in
    test.addCleanup(app.dependency_overrides.pop, current_principal, None)
    return signed_in


def seed_user(engine, user_id: UUID = OWNER, role: str = 'admin', status: str = 'active') -> UUID:
    with engine.begin() as connection:
        connection.execute(text(
            'INSERT INTO users (id, email, display_name, password_hash, role, status, created_at, updated_at, password_changed_at) '
            "VALUES (:id, :email, 'Synthetic user', 'synthetic-hash', :role, :status, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"),
            {'id': user_id.hex if engine.dialect.name == 'sqlite' else user_id,
             'email': f'{user_id.hex[-4:]}@example.com', 'role': role, 'status': status})
    return user_id


class Owned:
    """Test proxy that binds a scoped store/service to one owner unless a call names another."""

    SCOPED = {'save', 'get', 'list', 'compare', 'assess', 'summary'}

    def __init__(self, target, user_id: UUID = OWNER):
        self._target, self._user_id = target, user_id

    def __getattr__(self, name):
        value = getattr(self._target, name)
        if name in self.SCOPED and callable(value):
            def bound(*args, **kwargs):
                kwargs.setdefault('user_id', self._user_id)
                return value(*args, **kwargs)
            return bound
        return value
