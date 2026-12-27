"""Every route must be guarded by get_current_user (directly or via require(...)), except a fixed allow-list."""
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from depot_server.api import app
from depot_server.auth import get_current_user

PUBLIC = {
    ('GET', '/api/v1/depot/version'),
    ('GET', '/api/v1/depot/pictures/{picture_id:path}'),
    ('HEAD', '/api/v1/depot/pictures/{picture_id}'),
}


def _guarded(dep: Dependant) -> bool:
    return any(d.call is get_current_user or _guarded(d) for d in dep.dependencies)


def _routes() -> list[APIRoute]:
    return [r for r in app.routes if isinstance(r, APIRoute)]


def test_all_routes_require_authentication() -> None:
    unguarded = {
        (m, r.path) for r in _routes() for m in r.methods if not _guarded(r.dependant)
    }
    assert unguarded == PUBLIC


def test_route_walk_finds_routes() -> None:
    assert len(_routes()) > 30
