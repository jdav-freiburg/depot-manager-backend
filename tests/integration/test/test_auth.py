"""Auth against the real backend image: tokens come from the fake IdP, there is no bypass."""
import subprocess

import httpx

from .. import settings
from ..conftest import Anon
from ..conftest import ApiAs

COMPOSE = ["docker", "compose", "-f", "tests/integration/docker-compose.yaml", "-p", "depot-it"]
TAG = {"name": "auth", "description": "auth test", "color": "#12ab34"}


def _assert_401(resp: httpx.Response) -> None:
    assert resp.status_code == 401, resp.text
    assert resp.headers["www-authenticate"].lower().startswith("bearer")


def test_no_token_401(anon: Anon) -> None:
    _assert_401(anon("v2").get("/me"))
    _assert_401(anon("v1").get("/users"))


def test_garbage_token_401(anon: Anon) -> None:
    client = anon("v2")
    for value in ("Bearer", "Bearer garbage", "Basic Zm9vOmJhcg=="):
        _assert_401(client.get("/me", headers={"Authorization": value}))


def test_expired_401(api_as: ApiAs) -> None:
    _assert_401(api_as(roles=["admin"], exp_in=-3600).get("/me"))


def test_wrong_audience_401(api_as: ApiAs) -> None:
    _assert_401(api_as(roles=["admin"], aud="someone-else").get("/me"))


def test_wrong_issuer_401(api_as: ApiAs) -> None:
    _assert_401(api_as(roles=["admin"], iss="http://evil.example").get("/me"))


def test_unknown_key_401(api_as: ApiAs) -> None:
    _assert_401(api_as(roles=["admin"], sign_with_unknown_key=True).get("/me"))


def test_v1_users_token_without_permission_403(api_as: ApiAs) -> None:
    assert api_as(roles=[], version="v1").get("/users").status_code == 403


def test_plain_user_tag_write_403(api_as: ApiAs) -> None:
    client = api_as(roles=[])
    assert client.get("/tag").status_code == 200
    assert client.post("/tag", json=TAG).status_code == 403


def test_manager_tag_write_200(api_as: ApiAs) -> None:
    resp = api_as(roles=["manager"]).post("/tag", json=TAG)
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == TAG["name"]


def test_me_reflects_roles(api_as: ApiAs) -> None:
    resp = api_as(roles=["manager"], sub="me-user", teams=["t1"]).get("/me")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == "me-user"
    assert "manager" in body["roles"]
    assert body["teams"] == ["t1"]
    assert "tag:edit" in body["permissions"]
    assert "user:list" not in body["permissions"]


def _exec(code: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [*COMPOSE, "exec", "-T", "backend", "python", "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_devtools_not_in_image() -> None:
    # Guard against passing vacuously (container missing / not running).
    assert _exec("import depot_server").returncode == 0
    result = _exec("import depot_server.devtools")
    assert result.returncode != 0
    assert "ModuleNotFoundError" in result.stderr


def test_v1_users_lists_directory_user_from_idp(api_as: ApiAs) -> None:
    # End-to-end: compose env -> config -> AuthentikDirectory -> fake Authentik users API.
    uuid = "11111111-2222-3333-4444-555555555555"
    reg = httpx.post(
        f"{settings.FAKE_IDP_URL}/test/users",
        json={"uuid": uuid, "name": "Dir User", "email": "dir@example.org", "roles": ["manager"]},
        timeout=5,
    )
    reg.raise_for_status()
    try:
        resp = api_as(roles=["admin"], version="v1").get("/users")
        assert resp.status_code == 200, resp.text
        by_sub = {u["sub"]: u for u in resp.json()}
        assert uuid in by_sub
        assert by_sub[uuid]["email"] == "dir@example.org"
        assert "manager" in by_sub[uuid]["roles"]
    finally:
        httpx.delete(f"{settings.FAKE_IDP_URL}/test/users", timeout=5)
