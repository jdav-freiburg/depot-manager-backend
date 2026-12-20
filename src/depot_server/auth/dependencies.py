import logging
from collections.abc import Awaitable, Callable
from functools import cache

import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from depot_server.auth.permissions import Permission
from depot_server.auth.user import CurrentUser
from depot_server.auth.verifier import IdpUnavailable, InvalidToken, TokenVerifier
from depot_server.config import config

logger = logging.getLogger(__name__)

_HTTP_TIMEOUT_SECONDS = 5.0
_bearer = HTTPBearer(auto_error=False)


@cache
def get_token_verifier() -> TokenVerifier:
    """Process-wide verifier, created lazily on first use (never at import time)."""
    http = httpx.AsyncClient(timeout=_HTTP_TIMEOUT_SECONDS)
    return TokenVerifier(
        metadata_url=config.oauth2.server_metadata_url,
        audience=config.oauth2.effective_audience,
        http=http,
    )


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    verifier: TokenVerifier = Depends(get_token_verifier),
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials.strip():
        raise _unauthorized("Not authenticated")
    try:
        claims = await verifier.verify(credentials.credentials)
    except InvalidToken as exc:
        logger.debug("Rejected token: %s", exc)
        raise _unauthorized("Invalid token") from exc
    except IdpUnavailable as exc:
        logger.warning("Identity provider unavailable: %s", exc)
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc
    try:
        return CurrentUser.from_claims(
            claims, config.oauth2.roles_claim, config.oauth2.teams_claim
        )
    except (KeyError, ValueError) as exc:
        raise _unauthorized("Invalid token") from exc


def require(*permissions: Permission) -> Callable[..., Awaitable[CurrentUser]]:
    """Dependency factory: the current user must hold all of ``permissions``."""

    async def dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.has(*permissions):
            raise HTTPException(
                status_code=403,
                detail="Missing permission: " + ", ".join(p.value for p in permissions),
            )
        return user

    return dependency
