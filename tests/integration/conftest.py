"""Fixtures for the integration tests.

The tests expect the docker compose stack in this folder to be running
(`make integration_up`, or just `make integration`).
"""
import asyncio
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
import socket
import time
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from . import settings
from .artifacts import database
from .artifacts import tokens
from .artifacts.mailbox import Mailbox


# Client factory fixtures
ApiAs = Callable[..., httpx.Client]
Anon = Callable[..., httpx.Client]


def _base_url(version: str) -> str:
    return {"v1": settings.API_V1, "v2": settings.API_V2}[version]


def _reachable() -> list[str]:
    """Return a list of problems; empty when every service answers."""
    problems = []
    try:
        httpx.get(f"{settings.API_V1}/version", timeout=2).raise_for_status()
    except httpx.HTTPError as e:
        problems.append(f"backend at {settings.API_URL}: {e!r}")
    try:
        httpx.get(f"{settings.FAKE_IDP_URL}/.well-known/openid-configuration", timeout=2).raise_for_status()
    except httpx.HTTPError as e:
        problems.append(f"fake IdP at {settings.FAKE_IDP_URL}: {e!r}")
    try:
        httpx.get(f"{settings.MAILPIT_URL}/readyz", timeout=2).raise_for_status()
    except httpx.HTTPError as e:
        problems.append(f"mailpit at {settings.MAILPIT_URL}: {e!r}")

    try:
        host, _, port = settings.REDIS_ADDR.rpartition(":")
        with socket.create_connection((host, int(port)), timeout=2) as sock:
            sock.sendall(b"PING\r\n")
            if not sock.recv(64).startswith(b"+PONG"):
                problems.append(f"redis at {settings.REDIS_ADDR}: unexpected reply to PING")
    except OSError as e:
        problems.append(f"redis at {settings.REDIS_ADDR}: {e!r}")

    async def check_db() -> None:
        conn = await asyncpg.connect(settings.DB_DSN, timeout=2)
        await conn.close()

    try:
        asyncio.run(check_db())
    except (OSError, asyncpg.PostgresError, asyncio.TimeoutError) as e:
        problems.append(f"postgres at {settings.DB_DSN}: {e!r}")
    return problems


@pytest.fixture(scope="session", autouse=True)
def stack_ready() -> None:
    """Wait until backend, fake IdP, Postgres, Redis and Mailpit are reachable, else fail with a clear message."""
    deadline = time.monotonic() + settings.STACK_TIMEOUT
    while problems := _reachable():
        if time.monotonic() > deadline:
            pytest.fail(
                "Integration stack is not reachable. Start it with `make integration_up`.\n  "
                + "\n  ".join(problems),
                pytrace=False,
            )
        time.sleep(1)


@pytest.fixture(autouse=True)
def clean_db(stack_ready: None) -> None:
    """Start every test with empty tables (schema and migration state are kept)."""
    async def run() -> None:
        conn = await database.connect(settings.DB_DSN)
        try:
            await database.truncate_all(conn)
        finally:
            await conn.close()

    asyncio.run(run())


@pytest.fixture
def api_as(stack_ready: None) -> Iterator[ApiAs]:
    """Factory for authenticated clients: ``api_as(roles=["admin"], sub="x", version="v1", **claims)``.

    Tokens are minted per call (function scope), so a restarted IdP never leaves stale tokens.
    """
    clients: list[httpx.Client] = []

    def factory(roles: Sequence[str] = (), sub: str = "it-user", version: str = "v2",
                **claims: Any) -> httpx.Client:  # Any: claim values are arbitrary JSON
        token = tokens.mint(sub=sub, roles=roles, **claims)
        client = httpx.Client(
            base_url=_base_url(version), timeout=10, headers={"Authorization": f"Bearer {token}"}
        )
        clients.append(client)
        return client

    try:
        yield factory
    finally:
        for client in clients:
            client.close()


@pytest.fixture
def anon(stack_ready: None) -> Iterator[Anon]:
    """Factory for clients without Authorization header: ``anon(version="v2")``."""
    clients: list[httpx.Client] = []

    def factory(version: str = "v2") -> httpx.Client:
        client = httpx.Client(base_url=_base_url(version), timeout=10)
        clients.append(client)
        return client

    try:
        yield factory
    finally:
        for client in clients:
            client.close()


@pytest.fixture
def api(api_as: ApiAs) -> httpx.Client:
    """v2 API client authenticated as admin."""
    return api_as(roles=["admin"])


@pytest_asyncio.fixture
async def db(stack_ready: None) -> AsyncIterator[asyncpg.Connection]:
    """Direct connection to the backend's Postgres to verify persisted state."""
    conn = await database.connect(settings.DB_DSN)
    try:
        yield conn
    finally:
        await conn.close()


@pytest.fixture
def mailbox(stack_ready: None) -> Iterator[Mailbox]:
    """Mails caught by Mailpit; emptied before each test."""
    box = Mailbox(settings.MAILPIT_URL)
    box.clear()
    try:
        yield box
    finally:
        box.close()
