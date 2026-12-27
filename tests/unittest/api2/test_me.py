from fastapi import FastAPI
from fastapi.testclient import TestClient

from depot_server.api2.me import router

from .conftest import AsUser


def test_me_returns_permissions(as_user: AsUser) -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/v2/depot")
    as_user(app, "handout", id="u-handout", teams=("t1",))
    client = TestClient(app)

    response = client.get("/api/v2/depot/me")

    assert response.status_code == 200
    assert response.json() == {
        "id": "u-handout",
        "name": None,
        "email": None,
        "roles": ["handout"],
        "teams": ["t1"],
        "permissions": ["reservation:handout", "reservation:read_all", "reservation:return"],
    }


def test_me_without_token_is_401() -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/v2/depot")
    response = TestClient(app).get("/api/v2/depot/me")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
