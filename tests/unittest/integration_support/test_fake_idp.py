import asyncio
import base64
from collections.abc import Iterator
import json
from typing import Any

from authlib.jose import JsonWebKey, JsonWebToken, JWTClaims
from fastapi.testclient import TestClient
import httpx
import pytest

from depot_server.auth.directory.authentik import AuthentikDirectory
from depot_server.auth.verifier import InvalidToken, TokenVerifier
from depot_server.config.config import AuthentikDirectoryConfig
from tests.integration.fake_idp import app as idp_module
from tests.integration.fake_idp.app import app

client = TestClient(app)


def _mint(body: dict[str, Any]) -> str:
    resp = client.post("/test/token", json=body)
    assert resp.status_code == 200
    return resp.json()["access_token"]


def _decode(token: str) -> JWTClaims:
    keys = JsonWebKey.import_key_set(client.get("/jwks").json())
    return JsonWebToken(["RS256"]).decode(token, keys)


def test_discovery_points_to_jwks() -> None:
    data = client.get("/.well-known/openid-configuration").json()
    assert data["issuer"] == "http://fake-idp:8080"
    assert data["jwks_uri"] == "http://fake-idp:8080/jwks"
    assert data["id_token_signing_alg_values_supported"] == ["RS256"]


def test_token_verifies_against_jwks() -> None:
    token = _mint({"roles": ["admin"], "teams": ["t1"]})
    claims = _decode(token)
    claims.validate()
    assert claims["iss"] == "http://fake-idp:8080"
    assert claims["aud"] == "depot-it"
    assert claims["roles"] == ["admin"]
    assert claims["teams"] == ["t1"]
    jwk = client.get("/jwks").json()["keys"][0]
    assert claims.header["kid"] == jwk["kid"]
    assert claims.header["alg"] == "RS256"
    assert jwk["use"] == "sig" and jwk["alg"] == "RS256"
    assert "d" not in jwk


def test_defaults_empty_roles_and_teams() -> None:
    claims = _decode(_mint({}))
    assert claims["roles"] == []
    assert claims["teams"] == []
    assert claims["sub"] == "it-user"
    assert claims["exp"] - claims["iat"] == 3600


def test_overrides_and_extra() -> None:
    claims = _decode(
        _mint(
            {
                "aud": "other",
                "iss": "http://evil",
                "exp_in": -60,
                "extra": {"email": "a@b.c"},
            }
        )
    )
    assert claims["aud"] == "other"
    assert claims["iss"] == "http://evil"
    assert claims["email"] == "a@b.c"
    assert claims["exp"] < claims["iat"]


# --- unknown key, users API, cross-checks against the real consumers -------------------------

AUTH = {"Authorization": "Bearer integration-token"}


@pytest.fixture(autouse=True)
def _reset_users() -> Iterator[None]:
    client.delete("/test/users")
    yield
    client.delete("/test/users")


def test_unknown_key_token_not_in_jwks() -> None:
    token = _mint({"sign_with_unknown_key": True})
    kids = {k["kid"] for k in client.get("/jwks").json()["keys"]}
    hdr = json.loads(base64.urlsafe_b64decode(token.split(".")[0] + "=="))
    assert hdr["kid"] not in kids


def test_users_api_requires_token() -> None:
    assert client.get("/api/v3/core/users/").status_code == 401
    assert client.get("/api/v3/core/users/", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_register_and_list_users_shape() -> None:
    reg = client.post(
        "/test/users",
        json={"uuid": "u1", "name": "Ann", "username": "ann", "email": "a@b.c", "locale": "de_de",
              "roles": ["manager"], "teams": ["t1"]},
    )
    assert reg.status_code == 200
    data = client.get("/api/v3/core/users/", headers=AUTH).json()
    assert data["pagination"]["next"] == 0
    [u] = data["results"]
    assert u["uuid"] == "u1" and u["name"] == "Ann" and u["username"] == "ann" and u["email"] == "a@b.c"
    assert u["attributes"]["settings"]["locale"] == "de_de"
    assert sorted(g["name"] for g in u["groups_obj"]) == ["depot-role-manager", "depot-team-t1"]


def test_uuid_filter_and_is_active() -> None:
    client.post("/test/users", json={"uuid": "a"})
    client.post("/test/users", json={"uuid": "b", "is_active": False})

    def ids(**params: str) -> list[str]:
        return [u["uuid"] for u in client.get("/api/v3/core/users/", headers=AUTH, params=params).json()["results"]]
    assert ids() == ["a", "b"]
    assert ids(uuid="b") == ["b"]
    assert ids(is_active="true") == ["a"]
    assert ids(uuid="zzz") == []


def test_pagination_next() -> None:
    for i in range(3):
        client.post("/test/users", json={"uuid": f"u{i}"})
    p1 = client.get("/api/v3/core/users/", headers=AUTH, params={"page_size": 2}).json()
    assert p1["pagination"]["next"] == 2 and len(p1["results"]) == 2
    p2 = client.get("/api/v3/core/users/", headers=AUTH, params={"page_size": 2, "page": 2}).json()
    assert p2["pagination"]["next"] == 0 and len(p2["results"]) == 1


def _asgi_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=idp_module.app), base_url=idp_module.ISSUER)


def test_authentik_directory_against_fake_idp() -> None:
    client.post("/test/users", json={"uuid": "00000000-0000-4000-8000-0000000000a1", "name": "Ann", "email": "a@b.c",
                                     "locale": "de_de", "roles": ["manager"], "teams": ["t1", "t2"]})
    client.post("/test/users", json={"uuid": "gone", "is_active": False})

    async def run() -> None:
        async with _asgi_http() as http:
            d = AuthentikDirectory(
                AuthentikDirectoryConfig(base_url="http://fake-idp:8080", token="integration-token"), http
            )
            users = await d.list_users()
            assert [u.id for u in users] == ["00000000-0000-4000-8000-0000000000a1"]
            u = users[0]
            assert (u.name, u.email, u.locale) == ("Ann", "a@b.c", "de_de")
            assert u.roles == ("manager",) and u.teams == ("t1", "t2")
            d2 = AuthentikDirectory(
                AuthentikDirectoryConfig(base_url="http://fake-idp:8080", token="integration-token"), http
            )
            assert (await d2.get_user("00000000-0000-4000-8000-0000000000a1")).roles == ("manager",)
            assert await d2.get_user("nobody") is None

    asyncio.run(run())


def test_token_verifier_against_fake_idp() -> None:
    good = _mint({"roles": ["admin"]})
    unknown = _mint({"sign_with_unknown_key": True})
    wrong_aud = _mint({"aud": "other"})
    expired = _mint({"exp_in": -3600})

    async def run() -> None:
        async with _asgi_http() as http:
            v = TokenVerifier(
                idp_module.ISSUER + "/.well-known/openid-configuration", "depot-it", http
            )
            claims = await v.verify(good)
            assert claims["roles"] == ["admin"]
            for bad in (unknown, wrong_aud, expired):
                with pytest.raises(InvalidToken):
                    await v.verify(bad)

    asyncio.run(run())
