from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from depot_server.auth import CurrentUser, get_current_user

router = APIRouter()


class MeResponse(BaseModel):
    id: str
    name: Optional[str]
    email: Optional[str]
    roles: list[str]
    teams: list[str]
    permissions: list[str]

    @classmethod
    def from_user(cls, user: CurrentUser) -> "MeResponse":
        return cls(
            id=user.id,
            name=user.name,
            email=user.email,
            roles=list(user.roles),
            teams=list(user.teams),
            permissions=sorted(p.value for p in user.permissions),
        )


@router.get("/me")
async def get_me(user: CurrentUser = Depends(get_current_user)) -> MeResponse:
    """Return the logged-in user with roles, teams and resolved permissions"""
    return MeResponse.from_user(user)
