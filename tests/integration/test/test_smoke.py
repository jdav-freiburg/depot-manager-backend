"""Smoke tests proving the full chain (API -> backend -> Postgres, mail catcher) is wired up."""
from uuid import UUID

import pytest


@pytest.mark.asyncio
async def test_tag_roundtrip_api_to_db(api, db):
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


def test_mailbox_reachable(mailbox):
    assert mailbox.messages() == []


# Expectations follow the current (old) helper/auth.py; the auth rewrite
# (auth plan Task 15) replaces them. If CI disagrees, report it, do not bend the expectation.
def test_v1_users_without_token_rejected(anon):
    resp = anon("v1").get("/users")
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Not authenticated"


def test_v1_users_token_accepted_roles_read(api_as):
    resp = api_as(roles=[], version="v1").get("/users")
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Not admin"
