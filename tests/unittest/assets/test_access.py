import pytest

from depot_server.auth import CurrentUser, Permission
from depot_server.auth.permissions import resolve_permissions
from depot_server.db2.models import Asset
from depot_server.db2.models.asset.enums import Visibility
from depot_server.logic.assets.access import can_read, readable_visibilities


def _user(*roles: str) -> CurrentUser:
    return CurrentUser(id="u", roles=roles, permissions=resolve_permissions(roles))


def _asset(visibility: Visibility) -> Asset:
    return Asset(visibility=visibility)


@pytest.mark.parametrize("roles,expected", [
    ((), {Visibility.MEMBER}),
    (("handout",), {Visibility.MEMBER}),
    (("manager",), {Visibility.MEMBER, Visibility.INTERNAL}),
    (("admin",), {Visibility.MEMBER, Visibility.INTERNAL}),
])
def test_readable_visibilities_by_role(roles: tuple[str, ...], expected: set[Visibility]) -> None:
    assert readable_visibilities(_user(*roles)) == expected


def test_readable_visibilities_follows_the_read_internal_permission() -> None:
    with_perm = CurrentUser(id="u", permissions=frozenset({Permission.ASSET_READ_INTERNAL}))
    without = CurrentUser(id="u", permissions=frozenset({Permission.ASSET_EDIT}))

    assert readable_visibilities(with_perm) == {Visibility.MEMBER, Visibility.INTERNAL}
    assert readable_visibilities(without) == {Visibility.MEMBER}


@pytest.mark.parametrize("roles,visibility,expected", [
    ((), Visibility.MEMBER, True),
    ((), Visibility.INTERNAL, False),
    (("manager",), Visibility.MEMBER, True),
    (("manager",), Visibility.INTERNAL, True),
])
def test_can_read(roles: tuple[str, ...], visibility: Visibility, expected: bool) -> None:
    assert can_read(_user(*roles), _asset(visibility)) is expected


def test_can_read_agrees_with_readable_visibilities() -> None:
    for roles in ((), ("handout",), ("manager",), ("admin",)):
        user = _user(*roles)
        for visibility in Visibility:
            assert can_read(user, _asset(visibility)) == (visibility in readable_visibilities(user))
