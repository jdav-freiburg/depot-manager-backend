"""Local verification of OIDC JWT access tokens against the IdP's JWKS.

- Discovery document + JWKS are cached for ``cache_seconds``. If a refresh fails,
  the cached keys keep being used for up to ``max_stale_seconds`` more.
- A token whose ``kid`` is not in the cached key set triggers at most one JWKS
  refetch per ``min_refetch_interval`` seconds (IdP key rotation), then the
  token is retried once against the new key set.
- Only asymmetric algorithms are accepted. The header ``alg`` is checked
  against the allow-list before anything else, and must fit the selected key's
  type/curve; decoding itself is restricted to the same allow-list.
"""

import asyncio
import base64
import binascii
import json
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx
from authlib.jose import JsonWebKey, JsonWebToken
from authlib.jose.rfc7517 import Key

logger = logging.getLogger(__name__)

ALLOWED_ALGS: tuple[str, ...] = (
    "RS256",
    "RS384",
    "RS512",
    "ES256",
    "ES384",
    "ES512",
    "PS256",
    "PS384",
    "PS512",
)

# alg → (required kty, required crv or None)
_ALG_KEY_REQUIREMENTS: dict[str, tuple[str, str | None]] = {
    "RS256": ("RSA", None),
    "RS384": ("RSA", None),
    "RS512": ("RSA", None),
    "PS256": ("RSA", None),
    "PS384": ("RSA", None),
    "PS512": ("RSA", None),
    "ES256": ("EC", "P-256"),
    "ES384": ("EC", "P-384"),
    "ES512": ("EC", "P-521"),
}

_MAX_TOKEN_LENGTH = 16 * 1024


class InvalidToken(Exception):
    """Token is missing, malformed, badly signed, expired or otherwise not acceptable."""


class IdpUnavailable(Exception):
    """Discovery document or JWKS could not be fetched."""


def _b64url_decode(segment: str) -> bytes:
    padded = segment + "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _parse_header(token: object) -> dict[str, Any]:
    if not isinstance(token, str) or not token or len(token) > _MAX_TOKEN_LENGTH:
        raise InvalidToken("malformed token")
    parts = token.split(".")
    if len(parts) != 3:
        raise InvalidToken("malformed token")
    try:
        header = json.loads(_b64url_decode(parts[0]))
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise InvalidToken("malformed token header") from exc
    if not isinstance(header, dict):
        raise InvalidToken("malformed token header")
    alg = header.get("alg")
    if not isinstance(alg, str) or alg not in ALLOWED_ALGS:
        raise InvalidToken("algorithm not allowed")
    kid = header.get("kid")
    if kid is not None and not isinstance(kid, str):
        raise InvalidToken("malformed kid")
    return header


def _parse_key_set(jwks: object) -> list[Key]:
    if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
        raise IdpUnavailable("JWKS document is malformed")
    keys: list[Key] = []
    for raw in jwks["keys"]:
        if not isinstance(raw, dict):
            continue
        if raw.get("kty") not in ("RSA", "EC"):
            # symmetric ("oct") or unknown key types are never usable here
            continue
        if raw.get("use") not in (None, "sig"):
            continue
        try:
            keys.append(JsonWebKey.import_key(raw))
        except Exception:  # noqa: BLE001 - skip unparsable keys, keep the rest
            logger.warning("Ignoring unparsable JWK with kid %r", raw.get("kid"))
    return keys


def _key_fits_alg(key: Key, alg: str) -> bool:
    kty, crv = _ALG_KEY_REQUIREMENTS[alg]
    params = key.as_dict(is_private=False)
    if params.get("kty") != kty:
        return False
    if crv is not None and params.get("crv") != crv:
        return False
    key_alg = params.get("alg")
    if key_alg is not None and key_alg != alg:
        return False
    return True


class TokenVerifier:
    def __init__(
        self,
        metadata_url: str,
        audience: str,
        http: httpx.AsyncClient,
        cache_seconds: int = 3600,
        leeway: int = 30,
        min_refetch_interval: int = 60,
        failure_backoff: float = 5,
        max_stale_seconds: int = 86400,
    ) -> None:
        if not isinstance(audience, str) or not audience.strip():
            # authlib skips the aud comparison for a falsy expected value: fail closed.
            raise ValueError("TokenVerifier requires a non-empty audience")
        self._metadata_url = metadata_url
        self._audience = audience
        self._http = http
        self._cache_seconds = cache_seconds
        self._leeway = leeway
        self._min_refetch_interval = min_refetch_interval
        self._failure_backoff = failure_backoff
        self._max_stale_seconds = max_stale_seconds
        self._jwt = JsonWebToken(list(ALLOWED_ALGS))
        self._lock = asyncio.Lock()
        self._clock: Callable[[], float] = time.monotonic

        self._issuer: str | None = None
        self._jwks_uri: str | None = None
        self._keys: list[Key] = []
        self._fetched_at: float | None = None
        self._last_kid_refetch: float | None = None
        self._last_refresh_failure: float | None = None

    async def verify(self, token: str) -> dict[str, Any]:  # Any: JWT claims are arbitrary JSON
        """Return the validated claims of ``token``.

        :raise InvalidToken: token not acceptable
        :raise IdpUnavailable: discovery document / JWKS could not be fetched
        """
        header = _parse_header(token)
        alg: str = header["alg"]
        kid: str | None = header.get("kid")

        await self._ensure_fresh()
        key = self._select_key(kid)
        if key is None and kid is not None:
            await self._refetch_for_unknown_kid(kid)
            key = self._select_key(kid)
        if key is None:
            raise InvalidToken("no matching signing key")
        if not _key_fits_alg(key, alg):
            raise InvalidToken("algorithm does not match key")

        assert self._issuer is not None
        claims_options = {
            "iss": {"essential": True, "value": self._issuer},
            "aud": {"essential": True, "value": self._audience},
            "exp": {"essential": True},
            "sub": {"essential": True},
        }
        try:
            claims = self._jwt.decode(token, key, claims_options=claims_options)
            claims.validate(leeway=self._leeway)
        except Exception as exc:  # noqa: BLE001 - any decode/validation failure is a bad token
            raise InvalidToken(str(exc) or exc.__class__.__name__) from exc
        if not isinstance(claims.get("sub"), str) or not claims["sub"]:
            raise InvalidToken("invalid sub")
        return dict(claims)

    def _select_key(self, kid: str | None) -> Key | None:
        if kid is None:
            # No kid: only unambiguous with exactly one key; never triggers a refetch.
            return self._keys[0] if len(self._keys) == 1 else None
        for key in self._keys:
            if key.kid == kid:
                return key
        return None

    def _is_fresh(self) -> bool:
        return (
            self._fetched_at is not None
            and self._clock() - self._fetched_at < self._cache_seconds
        )

    def _in_failure_backoff(self) -> bool:
        return (
            self._last_refresh_failure is not None
            and self._clock() - self._last_refresh_failure < self._failure_backoff
        )

    def _stale_usable(self) -> bool:
        """Cached keys exist and are within ``cache_seconds + max_stale_seconds``."""
        return (
            bool(self._keys)
            and self._issuer is not None
            and self._fetched_at is not None
            and self._clock() - self._fetched_at
            < self._cache_seconds + self._max_stale_seconds
        )

    async def _ensure_fresh(self) -> None:
        if self._is_fresh():
            return
        # Fail fast after a failed refresh, so waiters do not each repeat the slow fetch.
        if self._in_failure_backoff():
            if self._stale_usable():
                return
            raise IdpUnavailable("IdP recently unreachable")
        async with self._lock:
            if self._is_fresh():
                return
            if self._in_failure_backoff():
                if self._stale_usable():
                    return
                raise IdpUnavailable("IdP recently unreachable")
            try:
                await self._refresh()
            except IdpUnavailable:
                self._last_refresh_failure = self._clock()
                if self._stale_usable():
                    logger.warning("IdP refresh failed, serving cached keys")
                    return
                raise
            self._last_refresh_failure = None

    async def _refresh(self) -> None:
        """Fetch discovery doc + JWKS; caller holds the lock."""
        metadata = await self._get_json(self._metadata_url)
        issuer = metadata.get("issuer") if isinstance(metadata, dict) else None
        jwks_uri = metadata.get("jwks_uri") if isinstance(metadata, dict) else None
        if not isinstance(issuer, str) or not issuer:
            raise IdpUnavailable("discovery document lacks issuer")
        if not isinstance(jwks_uri, str) or not jwks_uri:
            raise IdpUnavailable("discovery document lacks jwks_uri")
        keys = _parse_key_set(await self._get_json(jwks_uri))
        self._issuer = issuer
        self._jwks_uri = jwks_uri
        self._keys = keys
        self._fetched_at = self._clock()

    async def _refetch_for_unknown_kid(self, kid: str) -> None:
        async with self._lock:
            if self._select_key(kid) is not None:
                return  # another request refreshed the keys meanwhile
            now = self._clock()
            if (
                self._last_kid_refetch is not None
                and now - self._last_kid_refetch < self._min_refetch_interval
            ):
                return
            # Count the attempt before fetching, so a failing IdP is not hammered either.
            self._last_kid_refetch = now
            assert self._jwks_uri is not None
            logger.info("Unknown kid %r, refetching JWKS", kid)
            self._keys = _parse_key_set(await self._get_json(self._jwks_uri))

    async def _get_json(self, url: str) -> Any:  # Any: parsed JSON, validated by the caller
        try:
            response = await self._http.get(url)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.error("Fetching %s failed: %s", url, exc)
            raise IdpUnavailable(f"fetching {url} failed") from exc
