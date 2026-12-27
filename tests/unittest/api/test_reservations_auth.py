from collections.abc import Callable, Iterator
from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
import pytest

from depot_server.api.models import ReservationState, ReservationType
from depot_server.api.reservations import router
from depot_server.auth import CurrentUser
from depot_server.auth.dependencies import get_current_user
from depot_server.auth.permissions import resolve_permissions
from depot_server.db import DbItemReservation, DbReservation

OWNER = 'owner'


def _user(*roles: str, id: str = 'u1', teams: tuple = ()) -> CurrentUser:
    return CurrentUser(id=id, roles=tuple(roles), teams=teams, permissions=resolve_permissions(roles))


def _reservation(user_id: str = OWNER, team_id: str | None = None,
                 state: ReservationState = ReservationState.RESERVED) -> DbReservation:
    return DbReservation(
        id=uuid4(), type=ReservationType.PRIVATE, code='SECRET', state=state, name='n',
        start=date.today() + timedelta(days=5), end=date.today() + timedelta(days=7),
        user_id=user_id, team_id=team_id, contact='c',
    )


class _EmptyAsyncIter:
    def __aiter__(self) -> '_EmptyAsyncIter':
        return self

    async def __anext__(self) -> None:
        raise StopAsyncIteration


class Env:
    """Handles on the test app, the mocked collections and the helpers of the `env` fixture."""
    app: FastAPI
    cols: MagicMock
    impl: AsyncMock
    client: TestClient
    login: Callable[[CurrentUser], None]
    stored: Callable[[DbReservation], DbReservation]
    items: Callable[..., None]


@pytest.fixture
def env() -> Iterator[Env]:
    app = FastAPI()
    app.include_router(router)
    with patch('depot_server.api.reservations.collections') as cols, \
            patch('depot_server.api.reservations.reservation_action_impl', new=AsyncMock()) as impl:
        cols.reservation_collection.find_one = AsyncMock()
        cols.reservation_collection.delete_one = AsyncMock(return_value=True)
        cols.reservation_collection.replace_one = AsyncMock(return_value=True)
        cols.item_reservation_collection.find = MagicMock(side_effect=lambda *a, **k: _EmptyAsyncIter())
        cols.item_reservation_collection.delete_many = AsyncMock()

        e = Env()
        e.app, e.cols, e.impl, e.client = app, cols, impl, TestClient(app)

        def login(user: CurrentUser) -> None:
            app.dependency_overrides[get_current_user] = lambda: user

        def stored(reservation: DbReservation) -> DbReservation:
            cols.reservation_collection.find_one.return_value = reservation
            return reservation

        def items(*pairs: tuple[UUID, ReservationState]) -> None:
            rid = cols.reservation_collection.find_one.return_value.id
            docs = [
                DbItemReservation(
                    id=uuid4(), reservation_id=rid, item_id=item_id, state=state,
                    start=date.today() + timedelta(days=5), end=date.today() + timedelta(days=7),
                )
                for item_id, state in pairs
            ]

            class _Iter:
                def __init__(self) -> None:
                    self._it = iter(docs)

                def __aiter__(self) -> '_Iter':
                    return self

                async def __anext__(self) -> DbItemReservation:
                    try:
                        return next(self._it)
                    except StopIteration:
                        raise StopAsyncIteration

            cols.item_reservation_collection.find = MagicMock(side_effect=lambda *a, **k: _Iter())

        e.login, e.stored, e.items = login, stored, items
        yield e


def _action_body(action: str, item_id: UUID | None = None) -> dict[str, list[dict[str, str]]]:
    return {'items': [{'item_id': str(item_id or uuid4()), 'action': action}]}


def _put_body() -> dict[str, object]:
    return {
        'type': 'private', 'name': 'n', 'start': str(date.today() + timedelta(days=5)),
        'end': str(date.today() + timedelta(days=7)), 'contact': 'c', 'items': [str(uuid4())],
    }


def test_owner_can_get(env: Env) -> None:
    env.login(_user(id=OWNER))
    r = env.stored(_reservation())
    res = env.client.get(f'/reservations/{r.id}')
    assert res.status_code == 200
    assert res.json()['code'] == 'SECRET'


def test_stranger_get_hides_code(env: Env) -> None:
    # v1 behaviour kept: strangers get the reservation without its handout code (no 403)
    env.login(_user(id='other'))
    r = env.stored(_reservation())
    res = env.client.get(f'/reservations/{r.id}')
    assert res.status_code == 200
    assert res.json().get('code') is None


def test_handout_can_get_foreign(env: Env) -> None:
    env.login(_user('handout', id='h'))
    r = env.stored(_reservation())
    res = env.client.get(f'/reservations/{r.id}')
    assert res.status_code == 200
    assert res.json()['code'] == 'SECRET'


def test_handout_take_foreign_allowed(env: Env) -> None:
    env.login(_user('handout', id='h'))
    r = env.stored(_reservation())
    item = uuid4()
    env.items((item, ReservationState.RESERVED))
    res = env.client.put(f'/reservations/{r.id}/action', json=_action_body('take', item))
    assert res.status_code == 204
    env.impl.assert_awaited_once()


def test_handout_return_foreign_allowed(env: Env) -> None:
    env.login(_user('handout', id='h'))
    r = env.stored(_reservation())
    item = uuid4()
    env.items((item, ReservationState.TAKEN))
    res = env.client.put(f'/reservations/{r.id}/action', json=_action_body('return', item))
    assert res.status_code == 204
    env.impl.assert_awaited_once()


def test_handout_remove_foreign_403(env: Env) -> None:
    env.login(_user('handout', id='h'))
    r = env.stored(_reservation())
    item = uuid4()
    env.items((item, ReservationState.RESERVED))
    res = env.client.put(f'/reservations/{r.id}/action', json=_action_body('remove', item))
    assert res.status_code == 403
    env.impl.assert_not_awaited()


def test_stranger_action_403(env: Env) -> None:
    env.login(_user(id='other'))
    r = env.stored(_reservation())
    res = env.client.put(f'/reservations/{r.id}/action', json=_action_body('take'))
    assert res.status_code == 403
    assert res.json()['detail'] == f'Cannot modify {r.id}'
    env.impl.assert_not_awaited()


def test_handout_edit_foreign_403(env: Env) -> None:
    env.login(_user('handout', id='h'))
    r = env.stored(_reservation())
    res = env.client.put(f'/reservations/{r.id}', json=_put_body())
    assert res.status_code == 403
    assert res.json()['detail'] == f'Cannot modify {r.id}'


def test_handout_delete_foreign_403(env: Env) -> None:
    env.login(_user('handout', id='h'))
    r = env.stored(_reservation())
    res = env.client.delete(f'/reservations/{r.id}')
    assert res.status_code == 403
    assert res.json()['detail'] == f'Cannot delete {r.id}'


def test_team_member_action_allowed(env: Env) -> None:
    env.login(_user(id='member', teams=('t1',)))
    r = env.stored(_reservation(team_id='t1'))
    res = env.client.put(f'/reservations/{r.id}/action', json=_action_body('remove'))
    assert res.status_code == 204
    env.impl.assert_awaited_once()


def test_admin_edit_any(env: Env) -> None:
    env.login(_user('admin', id='a'))
    r = env.stored(_reservation())
    env.cols.item_collection.collection.find = MagicMock(side_effect=lambda *a, **k: _EmptyAsyncIter())
    res = env.client.put(f'/reservations/{r.id}', json=_put_body())
    # passes the ownership check; fails later on unknown items
    assert res.status_code == 404


def test_admin_delete_taken(env: Env) -> None:
    env.login(_user('admin', id='a'))
    r = env.stored(_reservation(state=ReservationState.TAKEN))
    assert env.client.delete(f'/reservations/{r.id}').status_code == 204


def test_owner_delete_taken_400(env: Env) -> None:
    env.login(_user(id=OWNER))
    r = env.stored(_reservation(state=ReservationState.TAKEN))
    assert env.client.delete(f'/reservations/{r.id}').status_code == 400


def test_create_foreign_team_400(env: Env) -> None:
    env.login(_user('admin', id='a'))
    body = {**_put_body(), 'team_id': 'not-mine'}
    res = env.client.post('/reservations', json=body)
    assert res.status_code == 400
    assert res.json()['detail'] == 'User is not in team not-mine'


def _handout_put(env: Env, pairs: list[tuple[UUID, ReservationState]],
                 actions: list[tuple[UUID, str]]) -> Response:
    env.login(_user('handout', id='h'))
    r = env.stored(_reservation())
    env.items(*pairs)
    body = {'items': [{'item_id': str(i), 'action': a} for i, a in actions]}
    return env.client.put(f'/reservations/{r.id}/action', json=body)


def test_handout_return_and_broken_taken_allowed(env: Env) -> None:
    a, b = uuid4(), uuid4()
    res = _handout_put(env, [(a, ReservationState.TAKEN), (b, ReservationState.TAKEN)],
                       [(a, 'return'), (b, 'broken')])
    assert res.status_code == 204
    env.impl.assert_awaited_once()


def test_handout_broken_reserved_403(env: Env) -> None:
    a = uuid4()
    assert _handout_put(env, [(a, ReservationState.RESERVED)], [(a, 'broken')]).status_code == 403
    env.impl.assert_not_awaited()


def test_handout_return_reserved_403(env: Env) -> None:
    a = uuid4()
    assert _handout_put(env, [(a, ReservationState.RESERVED)], [(a, 'return')]).status_code == 403
    env.impl.assert_not_awaited()


def test_handout_return_problem_item_allowed(env: Env) -> None:
    a = uuid4()
    assert _handout_put(env, [(a, ReservationState.RETURN_PROBLEM)], [(a, 'return')]).status_code == 204
    env.impl.assert_awaited_once()


def test_handout_take_taken_403(env: Env) -> None:
    a = uuid4()
    assert _handout_put(env, [(a, ReservationState.TAKEN)], [(a, 'take')]).status_code == 403
    env.impl.assert_not_awaited()


def test_handout_mixed_states_403(env: Env) -> None:
    a, b = uuid4(), uuid4()
    res = _handout_put(env, [(a, ReservationState.TAKEN), (b, ReservationState.RESERVED)],
                       [(a, 'return'), (b, 'missing')])
    assert res.status_code == 403
    env.impl.assert_not_awaited()


def test_handout_unknown_item_400(env: Env) -> None:
    res = _handout_put(env, [], [(uuid4(), 'return')])
    assert res.status_code == 400
    assert res.json()['detail'] == 'Items must be in reservation'
    env.impl.assert_not_awaited()


def test_owner_broken_reserved_passes_to_impl(env: Env) -> None:
    env.login(_user(id=OWNER))
    r = env.stored(_reservation())
    a = uuid4()
    env.items((a, ReservationState.RESERVED))
    assert env.client.put(f'/reservations/{r.id}/action', json=_action_body('broken', a)).status_code == 204
    env.impl.assert_awaited_once()


def test_handout_take_and_remove_mixed_403(env: Env) -> None:
    env.login(_user('handout', id='h'))
    r = env.stored(_reservation())
    a, b = uuid4(), uuid4()
    env.items((a, ReservationState.RESERVED), (b, ReservationState.RESERVED))
    body = {'items': [
        {'item_id': str(a), 'action': 'take'},
        {'item_id': str(b), 'action': 'remove'},
    ]}
    assert env.client.put(f'/reservations/{r.id}/action', json=body).status_code == 403
    env.impl.assert_not_awaited()


def test_stranger_unknown_item_403(env: Env) -> None:
    env.login(_user(id='other'))
    r = env.stored(_reservation())
    env.items()
    res = env.client.put(f'/reservations/{r.id}/action', json=_action_body('return'))
    assert res.status_code == 403
    env.impl.assert_not_awaited()
