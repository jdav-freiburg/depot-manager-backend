"""Fixtures for the integration tests.

The tests expect the docker compose stack in this folder to be running
(`make integration_up`, or just `make integration`).
"""
import asyncio
import time
from typing import AsyncIterator, Iterator

import asyncpg
import httpx
import pytest
import pytest_asyncio

from . import settings
from .artifacts import database
from .artifacts.mailbox import Mailbox


def _reachable() -> list[str]:
    """Return a list of problems; empty when every service answers."""
    problems = []
    try:
        httpx.get(f"{settings.API_V1}/version", timeout=2).raise_for_status()
    except httpx.HTTPError as e:
        problems.append(f"backend at {settings.API_URL}: {e!r}")
    try:
        httpx.get(f"{settings.MAILPIT_URL}/readyz", timeout=2).raise_for_status()
    except httpx.HTTPError as e:
        problems.append(f"mailpit at {settings.MAILPIT_URL}: {e!r}")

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
    """Wait until backend, Postgres and Mailpit are reachable, else fail with a clear message."""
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
def clean_db(stack_ready) -> None:
    """Start every test with empty tables (schema and migration state are kept)."""
    async def run() -> None:
        conn = await database.connect(settings.DB_DSN)
        try:
            await database.truncate_all(conn)
        finally:
            await conn.close()

    asyncio.run(run())


@pytest.fixture(scope="session")
def api(stack_ready) -> Iterator[httpx.Client]:
    """HTTP client for the v2 API of the running backend."""
    with httpx.Client(base_url=settings.API_V2, timeout=10) as client:
        yield client


@pytest_asyncio.fixture
async def db(stack_ready) -> AsyncIterator[asyncpg.Connection]:
    """Direct connection to the backend's Postgres to verify persisted state."""
    conn = await database.connect(settings.DB_DSN)
    try:
        yield conn
    finally:
        await conn.close()


@pytest.fixture
def mailbox(stack_ready) -> Iterator[Mailbox]:
    """Mails caught by Mailpit; emptied before each test."""
    box = Mailbox(settings.MAILPIT_URL)
    box.clear()
    try:
        yield box
    finally:
        box.close()
