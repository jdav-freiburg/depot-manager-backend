from collections.abc import AsyncIterator, Iterator
from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from depot_server.api.models import ReservationState, ReservationType
from depot_server.auth import CurrentUser
from depot_server.auth.directory import DirectoryUnavailable, DirectoryUser, InMemoryDirectory, set_user_directory
from depot_server.db import DbReservation
from depot_server.helper.user import resolve_user_id_to_name
from depot_server.mail import reservation_item_removed, return_reservation_mail
from depot_server.mail.mailer import mailer
from depot_server.mail.manager_item_problem import ProblemItem, send_manager_item_problem

pytestmark = pytest.mark.asyncio


def _du(id: str, *roles: str, email: str | None = 'default', locale: str = 'en_us') -> DirectoryUser:
    return DirectoryUser(
        id=id, name=f'Name {id}', email=f'{id}@example.com' if email == 'default' else email,
        roles=tuple(roles), locale=locale,
    )


@pytest.fixture(autouse=True)
def reset_directory() -> Iterator[None]:
    yield
    set_user_directory(None)


@pytest.fixture
def send() -> Iterator[AsyncMock]:
    with patch.object(mailer, 'async_send_mail', new=AsyncMock()) as m:
        yield m


def _to(send: AsyncMock) -> str:
    """Recipient of the last awaited mail."""
    assert send.await_args is not None
    return send.await_args.args[2]


class _DownDirectory:
    async def get_user(self, user_id: str) -> DirectoryUser | None:
        raise DirectoryUnavailable()

    async def list_users(self) -> list[DirectoryUser]:
        raise DirectoryUnavailable()


def _reservation(user_id: str) -> DbReservation:
    return DbReservation(
        id=uuid4(), type=ReservationType.PRIVATE, code='C', state=ReservationState.RESERVED, name='n',
        start=date.today(), end=date.today() + timedelta(days=1), user_id=user_id, team_id=None, contact='c',
    )


async def test_item_problem_mail_goes_to_manager_and_admin_only(send: AsyncMock) -> None:
    set_user_directory(InMemoryDirectory([
        _du('m', 'manager'), _du('a', 'admin'), _du('u', 'user'), _du('noemail', 'manager', email=None),
    ]))
    sender = CurrentUser(id='s', name=None, email=None)
    await send_manager_item_problem(sender, [ProblemItem('broken', 'c', None)], None, None)
    assert sorted(c.args[2] for c in send.await_args_list) == ['a@example.com', 'm@example.com']
    assert send.await_args_list[0].args[3]['sender'] is sender


async def test_item_problem_mail_directory_down_sends_nothing(send: AsyncMock) -> None:
    set_user_directory(_DownDirectory())
    await send_manager_item_problem(CurrentUser(id='s'), [], None, None)
    send.assert_not_awaited()


async def test_item_removed_mail_to_owner_and_tolerates_down(send: AsyncMock) -> None:
    set_user_directory(InMemoryDirectory([_du('o', locale='de_de')]))
    await reservation_item_removed.send_reservation_item_removed(
        CurrentUser(id='s'), MagicMock(), _reservation('o'))
    assert _to(send) == 'o@example.com'
    send.reset_mock()
    set_user_directory(_DownDirectory())
    await reservation_item_removed.send_reservation_item_removed(
        CurrentUser(id='s'), MagicMock(), _reservation('o'))
    send.assert_not_awaited()


async def test_reminder_skips_when_directory_down(send: AsyncMock) -> None:
    set_user_directory(_DownDirectory())

    async def find(*a: object, **k: object) -> AsyncIterator[DbReservation]:
        yield _reservation('o')

    with patch.object(return_reservation_mail, 'collections') as cols, \
            patch.object(return_reservation_mail.config, 'reservation_automatic_return', False):
        cols.reservation_collection.find = find
        await return_reservation_mail.task_send_reminder_mail()
    send.assert_not_awaited()


async def test_reminder_sends_when_directory_up(send: AsyncMock) -> None:
    set_user_directory(InMemoryDirectory([_du('o')]))

    async def find(*a: object, **k: object) -> AsyncIterator[DbReservation]:
        yield _reservation('o')

    with patch.object(return_reservation_mail, 'collections') as cols, \
            patch.object(return_reservation_mail.config, 'reservation_automatic_return', False):
        cols.reservation_collection.find = find
        await return_reservation_mail.task_send_reminder_mail()
    assert _to(send) == 'o@example.com'


async def test_templates_render_with_directory_objects() -> None:
    user = _du('o')
    sender = CurrentUser(id='s')
    item = MagicMock(external_id='x')
    item.name = 'Rope'
    res = _reservation('o')
    ctx = {'user': user, 'sender': sender, 'item': item, 'reservation': res}
    for name in ('reservation_item_removed', 'return_reservation_reminder'):
        for ext in ('html', 'txt'):
            mailer._render_template('en_us', f'{name}.{ext}', **ctx)
    pi = ProblemItem('broken', 'c', MagicMock())
    for ext in ('html', 'txt'):
        mailer._render_template('en_us', f'manager_item_problem.{ext}', user=user, sender=sender,
                                items=[pi], reservation=None, comment=None)


async def test_resolve_name_fallback_to_id() -> None:
    set_user_directory(InMemoryDirectory([_du('known')]))
    assert await resolve_user_id_to_name('known') == 'Name known'
    assert await resolve_user_id_to_name('nope') == 'nope'
    set_user_directory(_DownDirectory())
    assert await resolve_user_id_to_name('known') == 'known'


class _DownWithCause(_DownDirectory):
    async def get_user(self, user_id: str) -> DirectoryUser | None:
        raise DirectoryUnavailable("boom-cause check directory token")

    async def list_users(self) -> list[DirectoryUser]:
        raise DirectoryUnavailable("boom-cause check directory token")


async def test_consumers_log_directory_failure_cause(send: AsyncMock, caplog: pytest.LogCaptureFixture) -> None:
    import logging
    set_user_directory(_DownWithCause())
    with caplog.at_level(logging.DEBUG):
        await send_manager_item_problem(CurrentUser(id='s'), [], None, None)
        assert 'boom-cause' in caplog.text
        caplog.clear()
        await reservation_item_removed.send_reservation_item_removed(
            CurrentUser(id='s'), MagicMock(), _reservation('o'))
        assert 'boom-cause' in caplog.text
        caplog.clear()

        async def find(*a: object, **k: object) -> AsyncIterator[DbReservation]:
            yield _reservation('o')

        with patch.object(return_reservation_mail, 'collections') as cols, \
                patch.object(return_reservation_mail.config, 'reservation_automatic_return', False):
            cols.reservation_collection.find = find
            await return_reservation_mail.task_send_reminder_mail()
        assert 'boom-cause' in caplog.text
        caplog.clear()
        assert await resolve_user_id_to_name('o') == 'o'
        assert 'boom-cause' in caplog.text


async def test_reminder_survives_unexpected_lookup_error(send: AsyncMock) -> None:
    class _Flaky:
        async def get_user(self, user_id: str) -> DirectoryUser:
            if user_id == 'bad':
                raise RuntimeError('unexpected')
            return _du(user_id)

    set_user_directory(_Flaky())

    async def find(*a: object, **k: object) -> AsyncIterator[DbReservation]:
        yield _reservation('bad')
        yield _reservation('good')

    with patch.object(return_reservation_mail, 'collections') as cols, \
            patch.object(return_reservation_mail.config, 'reservation_automatic_return', False):
        cols.reservation_collection.find = find
        await return_reservation_mail.task_send_reminder_mail()
    assert _to(send) == 'good@example.com'
