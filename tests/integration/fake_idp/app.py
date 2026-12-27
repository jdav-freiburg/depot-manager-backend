"""Minimal fake OIDC IdP for the integration stack."""

import os
import time
from typing import Any
import uuid as uuidlib

from authlib.jose import JsonWebKey, jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

ISSUER = os.environ.get("FAKE_IDP_ISSUER", "http://fake-idp:8080")

_key = JsonWebKey.generate_key("RSA", 2048, is_private=True)
_public = _key.as_dict(is_private=False)
_public.update({"alg": "RS256", "use": "sig"})
KID = _public.setdefault("kid", _key.thumbprint())
_header = {"alg": "RS256", "kid": KID}

# Key that is never published in /jwks (token signed with it has an unknown kid).
_other_key = JsonWebKey.generate_key("RSA", 2048, is_private=True)
_other_header = {"alg": "RS256", "kid": "unknown-" + _other_key.thumbprint()}

DIRECTORY_TOKEN = os.environ.get("FAKE_IDP_DIRECTORY_TOKEN", "integration-token")
ROLE_PREFIX = "depot-role-"
TEAM_PREFIX = "depot-team-"
PAGE_SIZE = 100

_users: dict[str, dict[str, Any]] = {}

app = FastAPI()


class TokenRequest(BaseModel):
    sub: str = "it-user"
    roles: list[str] = []
    teams: list[str] = []
    aud: str = "depot-it"
    iss: str | None = None
    exp_in: int = 3600
    extra: dict[str, Any] = {}
    sign_with_unknown_key: bool = False


@app.get("/.well-known/openid-configuration")
def discovery() -> dict[str, object]:
    return {
        "issuer": ISSUER,
        "jwks_uri": f"{ISSUER}/jwks",
        "id_token_signing_alg_values_supported": ["RS256"],
    }


@app.get("/jwks")
def jwks() -> dict[str, object]:
    return {"keys": [_public]}


@app.post("/test/token")
def token(req: TokenRequest) -> dict[str, str]:
    now = int(time.time())
    claims = {
        "sub": req.sub,
        "roles": req.roles,
        "teams": req.teams,
        "aud": req.aud,
        "iss": req.iss or ISSUER,
        "iat": now,
        "nbf": now,
        "exp": now + req.exp_in,
        **req.extra,
    }
    header, key = (_other_header, _other_key) if req.sign_with_unknown_key else (_header, _key)
    return {"access_token": jwt.encode(header, claims, key).decode()}


class UserRequest(BaseModel):
    uuid: str | None = None
    name: str = "IT User"
    username: str | None = None
    email: str | None = None
    locale: str | None = None
    roles: list[str] = []
    teams: list[str] = []
    is_active: bool = True


@app.post("/test/users")
def register_user(req: UserRequest) -> dict[str, Any]:
    """Register a user served by the fake Authentik users API."""
    uid = req.uuid or str(uuidlib.uuid4())
    groups = [ROLE_PREFIX + r for r in req.roles] + [TEAM_PREFIX + t for t in req.teams]
    _users[uid] = {
        "pk": len(_users) + 1,
        "uuid": uid,
        "username": req.username or uid,
        "name": req.name,
        "email": req.email or "",
        "is_active": req.is_active,
        "attributes": {"settings": {"locale": req.locale}} if req.locale else {},
        "groups_obj": [{"pk": g, "name": g} for g in groups],
    }
    return _users[uid]


@app.delete("/test/users")
def reset_users() -> dict[str, Any]:
    _users.clear()
    return {}


def _require_directory_token(authorization: str | None = Header(default=None)) -> None:
    if authorization != f"Bearer {DIRECTORY_TOKEN}":
        raise HTTPException(status_code=401, detail="Invalid token")


@app.get("/api/v3/core/users/", dependencies=[Depends(_require_directory_token)])
def list_users(
    page: int = 1,
    page_size: int = PAGE_SIZE,
    uuid: str | None = None,
    is_active: bool | None = None,
) -> dict[str, Any]:
    users = [
        u
        for u in _users.values()
        if (uuid is None or u["uuid"] == uuid) and (is_active is None or u["is_active"] == is_active)
    ]
    start = (page - 1) * page_size
    total_pages = max(1, -(-len(users) // page_size))
    return {
        "pagination": {
            "next": page + 1 if page < total_pages else 0,
            "previous": page - 1 if page > 1 else 0,
            "count": len(users),
            "current": page,
            "total_pages": total_pages,
            "start_index": start + 1 if users else 0,
            "end_index": min(start + page_size, len(users)),
        },
        "results": users[start:start + page_size],
    }
