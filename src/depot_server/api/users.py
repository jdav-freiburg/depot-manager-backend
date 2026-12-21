from typing import List

import logging

from fastapi import APIRouter, Depends, HTTPException

from depot_server.api.models import User
from depot_server.auth import CurrentUser, Permission, get_current_user, require
from depot_server.auth.directory import DirectoryUnavailable, DirectoryUser, get_user_directory

logger = logging.getLogger(__name__)
router = APIRouter()


def _to_api(user: DirectoryUser, full: bool = True) -> User:
    if not full:
        return User(
            sub=user.id,
            name=user.name,
            email=user.email,
            phone_number=user.phone_number,
        )
    return User(
        sub=user.id,
        name=user.name,
        email=user.email,
        picture=user.picture,
        phone_number=user.phone_number,
        roles=list(user.roles),
        teams=list(user.teams),
    )


@router.get(
    '/users',
    tags=['Users'],
    response_model=List[User],
)
async def get_users(
        _user: CurrentUser = Depends(require(Permission.USER_LIST)),
) -> List[User]:
    try:
        users = await get_user_directory().list_users()
    except DirectoryUnavailable as exc:
        logger.warning("User directory unavailable: %s", exc)
        raise HTTPException(503, "User directory unavailable")
    return [_to_api(u) for u in users]


@router.get(
    '/users/{user_id}',
    tags=['Users'],
    response_model=User,
)
async def get_user(
        user_id: str,
        user_: CurrentUser = Depends(get_current_user),
) -> User:
    try:
        found = await get_user_directory().get_user(user_id)
    except DirectoryUnavailable as exc:
        logger.warning("User directory unavailable: %s", exc)
        raise HTTPException(503, "User directory unavailable")
    if found is None:
        raise HTTPException(404, "User not found")
    return _to_api(found, full=user_.has(Permission.USER_LIST))
