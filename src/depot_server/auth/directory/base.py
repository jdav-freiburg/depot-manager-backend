from typing import Optional, Protocol, runtime_checkable

from pydantic import BaseModel


class DirectoryUser(BaseModel):
    id: str
    name: str
    email: Optional[str]
    locale: str = 'en_us'
    roles: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    picture: Optional[str] = None
    phone_number: Optional[str] = None


class DirectoryUnavailable(Exception):
    """The user directory could not be reached."""


@runtime_checkable
class UserDirectory(Protocol):
    async def get_user(self, user_id: str) -> DirectoryUser | None: ...

    async def list_users(self) -> list[DirectoryUser]: ...
