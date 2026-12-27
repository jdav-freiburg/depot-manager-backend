import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
import time
from typing import Any

from authlib.jose import JsonWebKey, RSAKey, jwt
import httpx
import pytest
import pytest_asyncio

ISSUER = "https://idp.test"
AUDIENCE = "depot-aud"
METADATA_URL = f"{ISSUER}/.well-known/openid-configuration"
JWKS_URL = f"{ISSUER}/jwks"


def generate_rsa_key(kid: str) -> RSAKey:
    return JsonWebKey.generate_key("RSA", 2048, is_private=True, options={"kid": kid})


@pytest.fixture(scope="session")
def rsa_key() -> RSAKey:
    return generate_rsa_key("key-1")


@pytest.fixture
def base_claims() -> dict[str, Any]:
    now = int(time.time())
    return {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "user-1",
        "iat": now,
        "exp": now + 300,
    }


@pytest.fixture
def make_token(rsa_key: RSAKey) -> Callable[..., str]:
    def _make(
        claims: dict[str, Any],
        key: RSAKey | None = None,
        alg: str = "RS256",
        headers: dict[str, Any] | None = None,
    ) -> str:
        signing_key = key if key is not None else rsa_key
        header: dict[str, Any] = {"alg": alg}
        if signing_key.kid is not None:
            header["kid"] = signing_key.kid
        if headers:
            header.update(headers)
        header = {k: v for k, v in header.items() if v is not None}
        if "kid" not in header:
            # authlib copies the key's kid into the header; sign with a kid-less copy
            raw = signing_key.as_dict(is_private=True)
            raw.pop("kid", None)
            signing_key = JsonWebKey.import_key(raw)
        return jwt.encode(header, claims, signing_key).decode()

    return _make


@dataclass
class FakeIdp:
    keys: list[Any]
    requests: dict[str, int] = field(default_factory=lambda: {"metadata": 0, "jwks": 0})
    fail_with: Exception | None = None
    status_code: int = 200
    delay: float = 0

    def jwks(self) -> dict[str, Any]:
        return {"keys": [k.as_dict(is_private=False) for k in self.keys]}

    async def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == METADATA_URL:
            self.requests["metadata"] += 1
        elif url == JWKS_URL:
            self.requests["jwks"] += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail_with is not None:
            raise self.fail_with
        if self.status_code != 200:
            return httpx.Response(self.status_code, text="down")
        if url == METADATA_URL:
            return httpx.Response(200, json={"issuer": ISSUER, "jwks_uri": JWKS_URL})
        if url == JWKS_URL:
            return httpx.Response(200, json=self.jwks())
        return httpx.Response(404)


@pytest.fixture
def idp(rsa_key: RSAKey) -> FakeIdp:
    return FakeIdp(keys=[rsa_key])


@pytest_asyncio.fixture
async def http(idp: FakeIdp) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(idp.handler)) as client:
        yield client
