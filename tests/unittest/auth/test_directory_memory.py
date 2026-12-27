from collections.abc import Iterator

import pytest

from depot_server.auth.directory import (
    get_user_directory,
    set_user_directory,
)
from depot_server.auth.directory.base import DirectoryUser
from depot_server.auth.directory.memory import InMemoryDirectory


@pytest.fixture(autouse=True)
def reset_directory() -> Iterator[None]:
    set_user_directory(None)
    yield
    set_user_directory(None)


def _user(id: str) -> DirectoryUser:
    return DirectoryUser(id=id, name=f"User {id}", email=f"{id}@example.org")


@pytest.mark.asyncio
async def test_memory_get_user_found_and_missing() -> None:
    d = InMemoryDirectory([_user("a")])
    assert (await d.get_user("a")).name == "User a"
    assert await d.get_user("nope") is None


@pytest.mark.asyncio
async def test_memory_list_users() -> None:
    d = InMemoryDirectory([_user("a"), _user("b")])
    users = await d.list_users()
    assert {u.id for u in users} == {"a", "b"}
    users.clear()
    assert len(await d.list_users()) == 2


@pytest.mark.asyncio
async def test_set_user_directory_overrides_and_resets() -> None:
    custom = InMemoryDirectory([_user("x")])
    set_user_directory(custom)
    assert get_user_directory() is custom
    set_user_directory(None)
    default = get_user_directory()
    assert default is not custom
    assert isinstance(default, InMemoryDirectory)
    assert get_user_directory() is default
    assert await default.list_users() == []
