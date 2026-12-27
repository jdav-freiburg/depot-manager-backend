from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from depot_server.logic.assets.errors import InvalidAssetRequest
from depot_server.logic.errors import EntityNotFound, InvalidReference

_ERROR_STATUS: dict[type[Exception], int] = {
    EntityNotFound: 404,
    InvalidReference: 422,
    InvalidAssetRequest: 400,
}


class LogicErrorRoute(APIRoute):
    """Maps logic-layer domain errors to HTTP responses with a `{"detail": ...}` body."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def wrapped(request: Request) -> Response:
            try:
                return await handler(request)
            except Exception as exc:
                for kind, status in _ERROR_STATUS.items():
                    if isinstance(exc, kind):
                        return JSONResponse({"detail": str(exc)}, status_code=status)
                raise

        return wrapped
