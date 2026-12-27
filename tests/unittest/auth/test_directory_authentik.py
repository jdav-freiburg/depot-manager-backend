from collections.abc import Callable

import httpx
import pytest

from depot_server.auth.directory.authentik import AuthentikDirectory
from depot_server.auth.directory.base import DirectoryUnavailable
from depot_server.config.config import AuthentikDirectoryConfig


UA = '00000000-0000-4000-8000-00000000000a'
UB = '00000000-0000-4000-8000-00000000000b'
UZ = '00000000-0000-4000-8000-0000000000ff'


def _user(uuid: object, **kw: object) -> dict[str, object]:
    d: dict[str, object] = {
        'uuid': uuid,
        'name': f'Name {uuid}',
        'username': f'u{uuid}',
        'email': f'{uuid}@example.com',
        'attributes': {},
        'groups_obj': [],
    }
    d.update(kw)
    return d


def _make(handler: Callable[[httpx.Request], httpx.Response], **cfg_kw: object) -> AuthentikDirectory:
    cfg = AuthentikDirectoryConfig(
        base_url='https://auth.example.com/', token='secret-token', **cfg_kw
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AuthentikDirectory(cfg, http)


def _pages_handler(calls: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.headers['authorization'] == 'Bearer secret-token'
        assert request.url.path == '/api/v3/core/users/'
        assert request.url.params['is_active'] == 'true'
        if 'uuid' in request.url.params:
            u = request.url.params['uuid']
            res = [_user(UA)] if u == UA else []
            return httpx.Response(200, json={'pagination': {'next': 0}, 'results': res})
        if request.url.params.get('page', '1') == '1':
            return httpx.Response(
                200, json={'pagination': {'next': 2}, 'results': [_user(UA)]}
            )
        return httpx.Response(
            200,
            json={
                'pagination': {'next': 0},
                'results': [_user(UB), {'name': 'no uuid'}],
            },
        )

    return handler


@pytest.mark.asyncio
async def test_list_users_follows_pagination() -> None:
    calls: list[httpx.Request] = []
    d = _make(_pages_handler(calls))
    users = await d.list_users()
    assert [u.id for u in users] == [UA, UB]
    assert len(calls) == 2
    assert users[0].email == f'{UA}@example.com'
    assert users[0].locale == 'en_us'


@pytest.mark.asyncio
async def test_group_prefix_mapping() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                'pagination': {'next': 0},
                'results': [
                    _user(
                        UA,
                        email=None,
                        attributes={'settings': {'locale': 'de_de'}},
                        groups_obj=[
                            {'name': 'depot-role-manager'},
                            {'name': 'depot-team-jugend1'},
                            {'name': 'other'},
                        ],
                    )
                ],
            },
        )

    (u,) = await _make(handler).list_users()
    assert u.roles == ('manager',)
    assert u.teams == ('jugend1',)
    assert u.locale == 'de_de'
    assert u.email is None


@pytest.mark.asyncio
async def test_get_user_by_uuid() -> None:
    calls: list[httpx.Request] = []
    u = await _make(_pages_handler(calls)).get_user(UA)
    assert u is not None and u.id == UA
    assert calls[0].url.params['uuid'] == UA


@pytest.mark.asyncio
async def test_get_user_unknown_returns_none() -> None:
    assert await _make(_pages_handler([])).get_user(UZ) is None


@pytest.mark.asyncio
async def test_results_cached() -> None:
    calls: list[httpx.Request] = []
    d = _make(_pages_handler(calls))
    now = [0.0]
    d._clock = lambda: now[0]
    await d.list_users()
    await d.list_users()
    assert len(calls) == 2
    assert (await d.get_user(UA)) is not None  # from list cache
    assert len(calls) == 2
    now[0] = 1000.0
    await d.list_users()
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_get_user_cached() -> None:
    calls: list[httpx.Request] = []
    d = _make(_pages_handler(calls))
    await d.get_user(UA)
    await d.get_user(UA)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_http_error_raises_unavailable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('down')

    with pytest.raises(DirectoryUnavailable):
        await _make(boom).list_users()
    with pytest.raises(DirectoryUnavailable):
        await _make(lambda r: httpx.Response(503)).get_user(UA)
    with pytest.raises(DirectoryUnavailable):
        await _make(lambda r: httpx.Response(200, text='not json')).list_users()
    with pytest.raises(DirectoryUnavailable):
        await _make(lambda r: httpx.Response(200, json={'x': 1})).list_users()


@pytest.mark.asyncio
@pytest.mark.parametrize('status', [401, 403])
async def test_auth_error_message(status: int) -> None:
    with pytest.raises(DirectoryUnavailable, match='check directory token') as ei:
        await _make(lambda r: httpx.Response(status)).list_users()
    assert 'secret-token' not in str(ei.value)


@pytest.mark.asyncio
async def test_get_user_non_uuid_returns_none_without_call() -> None:
    calls: list[httpx.Request] = []
    d = _make(_pages_handler(calls))
    assert await d.get_user('not-a-uuid') is None
    assert len(calls) == 0


@pytest.mark.asyncio
async def test_get_user_miss_cached() -> None:
    calls: list[httpx.Request] = []
    d = _make(_pages_handler(calls))
    now = [0.0]
    d._clock = lambda: now[0]
    assert await d.get_user(UZ) is None
    assert await d.get_user(UZ) is None
    assert len(calls) == 1
    now[0] = d._cfg.cache_seconds + 1
    assert await d.get_user(UZ) is None
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_malformed_entries_skipped_or_sanitised() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                'pagination': {'next': 0},
                'results': [
                    _user(UA, name=5, username='bob'),
                    _user(UB, email=['x']),
                    _user(None),
                    _user(7),
                    'garbage',
                ],
            },
        )

    users = await _make(handler).list_users()
    assert [u.id for u in users] == [UA, UB]
    assert users[0].name == 'bob'
    assert users[1].email is None


@pytest.mark.asyncio
async def test_groups_obj_non_list_ignored() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={'pagination': {'next': 0}, 'results': [_user(UA, groups_obj=5)]},
        )

    (u,) = await _make(handler).list_users()
    assert u.roles == () and u.teams == ()


@pytest.mark.asyncio
async def test_get_user_uuid_normalised() -> None:
    calls: list[httpx.Request] = []
    d = _make(_pages_handler(calls))
    u = await d.get_user(UA.upper())
    assert u is not None and u.id == UA
    assert calls[0].url.params['uuid'] == UA


@pytest.mark.asyncio
async def test_misses_pruned() -> None:
    d = _make(_pages_handler([]))
    now = [0.0]
    d._clock = lambda: now[0]
    await d.get_user(UZ)
    await d.get_user('00000000-0000-4000-8000-0000000000fe')
    assert len(d._misses) == 2
    now[0] = d._cfg.cache_seconds + 1
    await d.get_user('00000000-0000-4000-8000-0000000000fd')
    assert len(d._misses) == 1


@pytest.mark.asyncio
async def test_miss_cleared_by_list_refresh() -> None:
    present = [False]

    def handler(request: httpx.Request) -> httpx.Response:
        res = [_user(UA)] if present[0] else []
        return httpx.Response(200, json={'pagination': {'next': 0}, 'results': res})

    d = _make(handler)
    assert await d.get_user(UA) is None
    present[0] = True
    await d.list_users()
    u = await d.get_user(UA)
    assert u is not None and u.id == UA
