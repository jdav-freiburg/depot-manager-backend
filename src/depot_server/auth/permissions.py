import logging
from collections.abc import Iterable
from enum import StrEnum
from typing import NamedTuple

logger = logging.getLogger(__name__)


class Permission(StrEnum):
    ITEM_EDIT = "item:edit"
    ITEM_DELETE = "item:delete"
    PICTURE_EDIT = "picture:edit"
    REPORT_EDIT = "report:edit"
    ITEM_GROUP_EDIT = "item_group:edit"
    STORAGE_LOCATION_EDIT = "storage_location:edit"
    TAG_EDIT = "tag:edit"
    ANNOUNCEMENT_EDIT = "announcement:edit"
    RESERVATION_READ_ALL = "reservation:read_all"
    RESERVATION_EDIT_ANY = "reservation:edit_any"
    RESERVATION_HANDOUT = "reservation:handout"
    RESERVATION_RETURN = "reservation:return"
    USER_LIST = "user:list"
    NOTIFY_ITEM_PROBLEM = "notify:item_problem"
    ASSET_EDIT = "asset:edit"
    ASSET_READ_INTERNAL = "asset:read_internal"


class RoleDef(NamedTuple):
    includes: tuple[str, ...]
    permissions: frozenset[Permission]


ROLES: dict[str, RoleDef] = {
    "handout": RoleDef(
        includes=(),
        permissions=frozenset(
            {
                Permission.RESERVATION_READ_ALL,
                Permission.RESERVATION_HANDOUT,
                Permission.RESERVATION_RETURN,
            }
        ),
    ),
    "manager": RoleDef(
        includes=("handout",),
        permissions=frozenset(
            {
                Permission.ITEM_EDIT,
                Permission.PICTURE_EDIT,
                Permission.ITEM_GROUP_EDIT,
                Permission.STORAGE_LOCATION_EDIT,
                Permission.TAG_EDIT,
                Permission.ANNOUNCEMENT_EDIT,
                Permission.NOTIFY_ITEM_PROBLEM,
                Permission.ASSET_EDIT,
                Permission.ASSET_READ_INTERNAL,
            }
        ),
    ),
    "admin": RoleDef(
        includes=("manager",),
        permissions=frozenset(Permission),
    ),
}


def _expand(role: str, seen: set[str]) -> None:
    """Collect ``role`` and everything it transitively includes into ``seen``."""
    if role in seen:
        return
    seen.add(role)
    for included in ROLES[role].includes:
        _expand(included, seen)


def _closure(roles: Iterable[str]) -> set[str]:
    seen: set[str] = set()
    for role in roles:
        if role not in ROLES:
            logger.debug("Ignoring unknown role %r", role)
            continue
        _expand(role, seen)
    return seen


def resolve_permissions(roles: Iterable[str]) -> frozenset[Permission]:
    """Union of permissions over ``roles`` including transitive ``includes``."""
    result: set[Permission] = set()
    for role in _closure(roles):
        result |= ROLES[role].permissions
    return frozenset(result)


def roles_granting(permission: Permission) -> frozenset[str]:
    """Every role whose resolved permission set contains ``permission``."""
    return frozenset(
        role for role in ROLES if permission in resolve_permissions([role])
    )
