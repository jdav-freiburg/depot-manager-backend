from depot_server.auth.permissions import (
    ROLES,
    Permission,
    resolve_permissions,
    roles_granting,
)


def test_handout_permissions() -> None:
    assert resolve_permissions(["handout"]) == {
        Permission.RESERVATION_READ_ALL,
        Permission.RESERVATION_HANDOUT,
        Permission.RESERVATION_RETURN,
    }


def test_manager_includes_handout() -> None:
    perms = resolve_permissions(["manager"])
    assert Permission.RESERVATION_HANDOUT in perms
    assert Permission.ITEM_DELETE not in perms


def test_admin_has_all() -> None:
    assert resolve_permissions(["admin"]) == frozenset(Permission)


def test_unknown_and_empty_roles() -> None:
    assert resolve_permissions(["nope"]) == frozenset()
    assert resolve_permissions([]) == frozenset()


def test_roles_granting() -> None:
    assert roles_granting(Permission.NOTIFY_ITEM_PROBLEM) == {"manager", "admin"}


def test_no_include_cycles() -> None:
    for role in ROLES:
        assert isinstance(resolve_permissions([role]), frozenset)


def test_manager_has_asset_permissions() -> None:
    perms = resolve_permissions(["manager"])
    assert Permission.ASSET_EDIT in perms and Permission.ASSET_READ_INTERNAL in perms


def test_handout_has_no_asset_permissions() -> None:
    perms = resolve_permissions(["handout"])
    assert Permission.ASSET_EDIT not in perms and Permission.ASSET_READ_INTERNAL not in perms
