import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from depot_server.api.users import router
from depot_server.auth import CurrentUser
from depot_server.auth.dependencies import get_current_user
from depot_server.auth.directory import DirectoryUnavailable, DirectoryUser, InMemoryDirectory, set_user_directory
from depot_server.auth.permissions import resolve_permissions


def _user(*roles: str) -> CurrentUser:
    return CurrentUser(id='me', roles=roles, permissions=resolve_permissions(roles))


class _Down:
    async def get_user(self, user_id):
        raise DirectoryUnavailable()

    async def list_users(self):
        raise DirectoryUnavailable()


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    set_user_directory(InMemoryDirectory([
        DirectoryUser(id='u1', name='One', email='one@example.com', roles=('user',)),
        DirectoryUser(id='u2', name='Two', email=None),
    ]))
    c = TestClient(app)
    c.login = lambda u: app.dependency_overrides.__setitem__(get_current_user, lambda: u)
    yield c
    set_user_directory(None)


def test_users_list_requires_permission(client):
    client.login(_user('user'))
    assert client.get('/users').status_code == 403
    client.login(_user('admin'))
    res = client.get('/users')
    assert res.status_code == 200
    assert {u['sub'] for u in res.json()} == {'u1', 'u2'}
    assert res.json()[0]['email'] == 'one@example.com'


def test_users_list_directory_down_503(client):
    set_user_directory(_Down())
    client.login(_user('admin'))
    assert client.get('/users').status_code == 503


def test_get_user(client):
    client.login(_user('user'))
    res = client.get('/users/u1')
    assert res.status_code == 200 and res.json()['sub'] == 'u1'


def _full_directory():
    set_user_directory(InMemoryDirectory([
        DirectoryUser(
            id='u3', name='Three', email='three@example.com', phone_number='+49 123',
            picture='https://example.com/p.png', roles=('manager',), teams=('t1',),
        ),
    ]))


def test_get_user_without_user_list_hides_roles_teams(client):
    _full_directory()
    client.login(_user('user'))
    res = client.get('/users/u3')
    assert res.status_code == 200
    body = res.json()
    assert body['sub'] == 'u3'
    assert body['name'] == 'Three'
    assert body['email'] == 'three@example.com'
    assert body['phoneNumber'] == '+49 123'
    assert body['roles'] is None
    assert body['teams'] is None
    assert body['picture'] is None


def test_get_user_with_user_list_full(client):
    _full_directory()
    client.login(_user('admin'))
    res = client.get('/users/u3')
    assert res.status_code == 200
    body = res.json()
    assert body['roles'] == ['manager']
    assert body['teams'] == ['t1']
    assert body['picture'] == 'https://example.com/p.png'


def test_get_user_unknown_404(client):
    client.login(_user('user'))
    assert client.get('/users/zzz').status_code == 404


def test_get_user_directory_down_503(client):
    set_user_directory(_Down())
    client.login(_user('user'))
    assert client.get('/users/u1').status_code == 503


def test_users_503_logs_cause(client, caplog):
    import logging

    class _D:
        async def list_users(self):
            raise DirectoryUnavailable("cause-xyz")

        async def get_user(self, user_id):
            raise DirectoryUnavailable("cause-xyz")

    set_user_directory(_D())
    client.login(_user('admin'))
    with caplog.at_level(logging.WARNING):
        assert client.get('/users').status_code == 503
        assert 'cause-xyz' in caplog.text
        caplog.clear()
        assert client.get('/users/u1').status_code == 503
        assert 'cause-xyz' in caplog.text
