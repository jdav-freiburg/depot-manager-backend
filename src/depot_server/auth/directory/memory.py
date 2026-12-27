from collections.abc import Iterable

from .base import DirectoryUser


class InMemoryDirectory:
    def __init__(self, users: Iterable[DirectoryUser] = ()) -> None:
        self._users: dict[str, DirectoryUser] = {u.id: u for u in users}

    async def get_user(self, user_id: str) -> DirectoryUser | None:
        return self._users.get(user_id)

    async def list_users(self) -> list[DirectoryUser]:
        return list(self._users.values())
