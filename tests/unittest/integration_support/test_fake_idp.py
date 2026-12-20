from authlib.jose import JsonWebKey, JsonWebToken
from fastapi.testclient import TestClient

from tests.integration.fake_idp.app import app

client = TestClient(app)


def _mint(body: dict) -> str:
    resp = client.post("/test/token", json=body)
    assert resp.status_code == 200
    return resp.json()["access_token"]


def _decode(token: str):
    keys = JsonWebKey.import_key_set(client.get("/jwks").json())
    return JsonWebToken(["RS256"]).decode(token, keys)


def test_discovery_points_to_jwks():
    data = client.get("/.well-known/openid-configuration").json()
    assert data["issuer"] == "http://fake-idp:8080"
    assert data["jwks_uri"] == "http://fake-idp:8080/jwks"
    assert data["id_token_signing_alg_values_supported"] == ["RS256"]


def test_token_verifies_against_jwks():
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


def test_defaults_empty_roles_and_teams():
    claims = _decode(_mint({}))
    assert claims["roles"] == []
    assert claims["teams"] == []
    assert claims["sub"] == "it-user"
    assert claims["exp"] - claims["iat"] == 3600


def test_overrides_and_extra():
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
