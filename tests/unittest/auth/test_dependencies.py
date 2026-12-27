from typing import Any

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from httpx import Response
import pytest

from depot_server.auth import CurrentUser, Permission, get_current_user, require
from depot_server.auth.dependencies import get_token_verifier
from depot_server.auth.verifier import IdpUnavailable, InvalidToken


class StubVerifier:
    def __init__(self, claims: dict[str, Any] | None = None, error: Exception | None = None) -> None:
        self.claims = claims
        self.error = error
        self.tokens: list[str] = []

    async def verify(self, token: str) -> dict[str, Any]:
        self.tokens.append(token)
        if self.error:
            raise self.error
        assert self.claims is not None
        return self.claims


def make_client(verifier: StubVerifier) -> TestClient:
    app = FastAPI()

    @app.get("/open")
    async def open_(user: CurrentUser = Depends(get_current_user)) -> dict[str, str]:
        return {"id": user.id}

    @app.get("/edit")
    async def edit(user: CurrentUser = Depends(require(Permission.ITEM_EDIT))) -> dict[str, str]:
        return {"id": user.id}

    @app.get("/both")
    async def both(
        user: CurrentUser = Depends(require(Permission.ITEM_EDIT, Permission.ITEM_DELETE)),
    ) -> dict[str, str]:
        return {"id": user.id}

    app.dependency_overrides[get_token_verifier] = lambda: verifier
    return TestClient(app)


def bearer(token: str = "tok") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def assert_401(resp: Response) -> None:
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


def test_no_header_401_with_www_authenticate() -> None:
    assert_401(make_client(StubVerifier({"sub": "u"})).get("/open"))


@pytest.mark.parametrize(
    "header", ["Basic dXNlcjpwYXNz", "Bearer", "Bearer ", "garbage", "Token abc", "Bearer  "]
)
def test_bad_authorization_header_401(header: str) -> None:
    verifier = StubVerifier({"sub": "u"})
    assert_401(make_client(verifier).get("/open", headers={"Authorization": header}))
    assert verifier.tokens == []


def test_basic_scheme_401() -> None:
    assert_401(
        make_client(StubVerifier({"sub": "u"})).get(
            "/open", headers={"Authorization": "Basic dXNlcjpwYXNz"}
        )
    )


def test_empty_bearer_401() -> None:
    assert_401(make_client(StubVerifier({"sub": "u"})).get("/open", headers={"Authorization": "Bearer "}))


def test_invalid_token_401() -> None:
    assert_401(make_client(StubVerifier(error=InvalidToken("bad"))).get("/open", headers=bearer()))


def test_idp_unavailable_503() -> None:
    resp = make_client(StubVerifier(error=IdpUnavailable("https://secret.idp/jwks"))).get(
        "/open", headers=bearer()
    )
    assert resp.status_code == 503
    assert "secret.idp" not in resp.text


def test_valid_token_returns_user() -> None:
    resp = make_client(StubVerifier({"sub": "user-1"})).get("/open", headers=bearer())
    assert resp.status_code == 200
    assert resp.json() == {"id": "user-1"}


def test_missing_permission_403() -> None:
    resp = make_client(StubVerifier({"sub": "u"})).get("/edit", headers=bearer())
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Missing permission: item:edit"


def test_permission_present_200() -> None:
    resp = make_client(StubVerifier({"sub": "u", "roles": ["admin"]})).get("/edit", headers=bearer())
    assert resp.status_code == 200


def test_multiple_permissions_all_required() -> None:
    resp = make_client(StubVerifier({"sub": "u", "roles": ["manager"]})).get("/both", headers=bearer())
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Missing permission: item:edit, item:delete"
    resp = make_client(StubVerifier({"sub": "u", "roles": ["admin"]})).get("/both", headers=bearer())
    assert resp.status_code == 200
