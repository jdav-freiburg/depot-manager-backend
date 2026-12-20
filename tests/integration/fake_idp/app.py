"""Minimal fake OIDC IdP for the integration stack."""

import os
import time
from typing import Any, Optional

from authlib.jose import JsonWebKey, jwt
from fastapi import FastAPI
from pydantic import BaseModel

ISSUER = os.environ.get("FAKE_IDP_ISSUER", "http://fake-idp:8080")

_key = JsonWebKey.generate_key("RSA", 2048, is_private=True)
_public = _key.as_dict(is_private=False)
_public.update({"alg": "RS256", "use": "sig"})
KID = _public.setdefault("kid", _key.thumbprint())
_header = {"alg": "RS256", "kid": KID}

app = FastAPI()


class TokenRequest(BaseModel):
    sub: str = "it-user"
    roles: list[str] = []
    teams: list[str] = []
    aud: str = "depot-it"
    iss: Optional[str] = None
    exp_in: int = 3600
    extra: dict[str, Any] = {}


@app.get("/.well-known/openid-configuration")
def discovery():
    return {
        "issuer": ISSUER,
        "jwks_uri": f"{ISSUER}/jwks",
        "id_token_signing_alg_values_supported": ["RS256"],
    }


@app.get("/jwks")
def jwks():
    return {"keys": [_public]}


@app.post("/test/token")
def token(req: TokenRequest):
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
    return {"access_token": jwt.encode(_header, claims, _key).decode()}
