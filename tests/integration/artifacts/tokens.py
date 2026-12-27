"""Access tokens for the integration tests, minted by the fake IdP (tests/integration/fake_idp)."""
from collections.abc import Sequence

import httpx

from .. import settings


def mint(sub: str = "it-user", roles: Sequence[str] = (), teams: Sequence[str] = (), **overrides: object) -> str:
    """Return a signed access token.

    ``overrides`` are passed through to the fake IdP (``aud``, ``iss``, ``exp_in``, ``extra``).
    """
    body = {"sub": sub, "roles": list(roles), "teams": list(teams), **overrides}
    resp = httpx.post(f"{settings.FAKE_IDP_URL}/test/token", json=body, timeout=5)
    resp.raise_for_status()
    return resp.json()["access_token"]
