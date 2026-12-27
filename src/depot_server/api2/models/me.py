from pydantic import BaseModel

from depot_server.auth import CurrentUser


class MeResponse(BaseModel):
    id: str
    name: str | None
    email: str | None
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
