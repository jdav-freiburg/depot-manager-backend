"""Smoke tests proving the full chain (API -> backend -> Postgres, mail catcher) is wired up."""
from uuid import UUID

import asyncpg
import httpx
import pytest

from ..artifacts.mailbox import Mailbox


@pytest.mark.asyncio
async def test_tag_roundtrip_api_to_db(api: httpx.Client, db: asyncpg.Connection) -> None:
    payload = {"name": "integration", "description": "created by the smoke test", "color": "#12AB34"}

    resp = api.post("/tag", json=payload)
    assert resp.status_code == 200, resp.text
    created = resp.json()
    tag_id = UUID(created["id"])

    # The row really landed in Postgres
    row = await db.fetchrow("SELECT id, name, description, color FROM depot_tag WHERE id = $1", tag_id)
    assert row is not None
    assert row["name"] == payload["name"]
    assert row["description"] == payload["description"]
    assert row["color"].lower() == payload["color"].lower()

    # ...and the API reads it back from there
    resp = api.get(f"/tag/{tag_id}")
    assert resp.status_code == 200, resp.text
    assert resp.json() == created


def test_mailbox_reachable(mailbox: Mailbox) -> None:
    assert mailbox.messages() == []
