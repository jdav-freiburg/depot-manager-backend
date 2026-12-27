from fastapi import APIRouter, Depends

from depot_server.auth import CurrentUser, get_current_user

from .models.me import MeResponse

router = APIRouter()


@router.get("/me")
async def get_me(user: CurrentUser = Depends(get_current_user)) -> MeResponse:
    """Return the logged-in user with roles, teams and resolved permissions"""
    return MeResponse.from_user(user)
