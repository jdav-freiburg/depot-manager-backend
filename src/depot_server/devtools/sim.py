"""Simulated current user for local development. Never shipped in the wheel."""
import os
from typing import Optional

from fastapi import Header

from depot_server.auth import CurrentUser
from depot_server.auth.permissions import resolve_permissions

DEV_USER_ID = 'dev-user'
DEV_USER_NAME = 'Dev User'
DEV_USER_EMAIL = 'dev@localhost'


def _split(value: Optional[str]) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(part for part in (p.strip() for p in value.split(',')) if part)


def simulated_user(x_dev_roles: Optional[str] = Header(None)) -> CurrentUser:
    roles = _split(x_dev_roles) or _split(os.environ.get('DEPOT_DEV_ROLES')) or ('admin',)
    return CurrentUser(
        id=DEV_USER_ID,
        name=DEV_USER_NAME,
        email=DEV_USER_EMAIL,
        roles=roles,
        teams=_split(os.environ.get('DEPOT_DEV_TEAMS')),
        permissions=resolve_permissions(roles),
    )
