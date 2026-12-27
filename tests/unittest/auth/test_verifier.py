import asyncio
import base64
from collections.abc import Callable
import hashlib
import hmac
import json
import time
from typing import Any
import uuid

from authlib.jose import RSAKey
import httpx
import pytest

from depot_server.auth.permissions import Permission, resolve_permissions
from depot_server.auth.user import CurrentUser
from depot_server.auth.verifier import IdpUnavailable, InvalidToken, TokenVerifier

from .conftest import AUDIENCE, ISSUER, METADATA_URL, FakeIdp, generate_rsa_key


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _segment(obj: Any) -> str:
    return _b64(json.dumps(obj).encode())


def _verifier(http: httpx.AsyncClient, **kwargs: Any) -> TokenVerifier:
    return TokenVerifier(METADATA_URL, AUDIENCE, http, **kwargs)


@pytest.mark.asyncio
async def test_valid_token_returns_claims(http: httpx.AsyncClient, make_token: Callable[..., str],
                                          base_claims: dict[str, Any]) -> None:
    claims = await _verifier(http).verify(make_token(base_claims))
    assert claims["sub"] == "user-1"
    assert claims["iss"] == ISSUER
    assert claims["aud"] == AUDIENCE


@pytest.mark.asyncio
async def test_audience_list_containing_audience_accepted(http: httpx.AsyncClient, make_token: Callable[..., str],
                                                          base_claims: dict[str, Any]) -> None:
    base_claims["aud"] = ["other", AUDIENCE]
    claims = await _verifier(http).verify(make_token(base_claims))
    assert claims["sub"] == "user-1"


@pytest.mark.asyncio
async def test_expired_token_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                      base_claims: dict[str, Any]) -> None:
    base_claims["exp"] = int(time.time()) - 120
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_expired_within_leeway_accepted(http: httpx.AsyncClient, make_token: Callable[..., str],
                                              base_claims: dict[str, Any]) -> None:
    base_claims["exp"] = int(time.time()) - 10
    claims = await _verifier(http).verify(make_token(base_claims))
    assert claims["sub"] == "user-1"


@pytest.mark.asyncio
async def test_nbf_in_future_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                      base_claims: dict[str, Any]) -> None:
    base_claims["nbf"] = int(time.time()) + 120
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_iat_in_future_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                      base_claims: dict[str, Any]) -> None:
    base_claims["iat"] = int(time.time()) + 120
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_wrong_audience_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                       base_claims: dict[str, Any]) -> None:
    base_claims["aud"] = "someone-else"
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_missing_audience_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                         base_claims: dict[str, Any]) -> None:
    del base_claims["aud"]
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_wrong_issuer_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                     base_claims: dict[str, Any]) -> None:
    base_claims["iss"] = "https://evil.test"
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_missing_issuer_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                       base_claims: dict[str, Any]) -> None:
    del base_claims["iss"]
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_missing_exp_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                    base_claims: dict[str, Any]) -> None:
    del base_claims["exp"]
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_missing_sub_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                    base_claims: dict[str, Any]) -> None:
    del base_claims["sub"]
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_alg_none_rejected(http: httpx.AsyncClient, base_claims: dict[str, Any], rsa_key: RSAKey) -> None:
    for alg in ("none", "None", "NONE"):
        token = f"{_segment({'alg': alg, 'kid': rsa_key.kid})}.{_segment(base_claims)}."
        with pytest.raises(InvalidToken):
            await _verifier(http).verify(token)


@pytest.mark.asyncio
async def test_hs256_with_public_key_as_secret_rejected(http: httpx.AsyncClient, base_claims: dict[str, Any],
                                                        rsa_key: RSAKey) -> None:
    secrets = [
        rsa_key.as_pem(is_private=False),
        json.dumps(rsa_key.as_dict(is_private=False)).encode(),
    ]
    for secret in secrets:
        signing_input = f"{_segment({'alg': 'HS256', 'kid': rsa_key.kid})}.{_segment(base_claims)}"
        sig = hmac.new(secret, signing_input.encode(), hashlib.sha256).digest()
        with pytest.raises(InvalidToken):
            await _verifier(http).verify(f"{signing_input}.{_b64(sig)}")


@pytest.mark.asyncio
async def test_bad_signature_rejected(http: httpx.AsyncClient, make_token: Callable[..., str],
                                      base_claims: dict[str, Any], rsa_key: RSAKey) -> None:
    other = generate_rsa_key(rsa_key.kid)
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(make_token(base_claims, key=other))


@pytest.mark.asyncio
async def test_garbage_and_empty_token_rejected(http: httpx.AsyncClient) -> None:
    verifier = _verifier(http)
    garbage = [
        "",
        "abc",
        "a.b.c",
        "a.b",
        "a.b.c.d.e",
        f"{_segment(['not', 'a', 'dict'])}.e30.",
        f"{_segment({'alg': 'RS256', 'kid': 5})}.e30.AAAA",
        f"{_segment({'alg': ['RS256']})}.e30.AAAA",
        f"{_segment({'alg': 'RS256', 'kid': 'key-1'})}.!!!.AAAA",
        f"{_segment({'alg': 'RS256', 'kid': 'key-1'})}.{_segment([1])}.AAAA",
        "ä.ö.ü",
    ]
    for token in garbage:
        with pytest.raises(InvalidToken):
            await verifier.verify(token)


@pytest.mark.asyncio
async def test_jwks_cached(http: httpx.AsyncClient, idp: FakeIdp, make_token: Callable[..., str],
                           base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http)
    await verifier.verify(make_token(base_claims))
    await verifier.verify(make_token(base_claims))
    assert idp.requests == {"metadata": 1, "jwks": 1}


@pytest.mark.asyncio
async def test_cache_expires_after_cache_seconds(http: httpx.AsyncClient, idp: FakeIdp,
                                                 make_token: Callable[..., str], base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http, cache_seconds=100)
    now = [1000.0]
    verifier._clock = lambda: now[0]
    await verifier.verify(make_token(base_claims))
    now[0] += 101
    await verifier.verify(make_token(base_claims))
    assert idp.requests == {"metadata": 2, "jwks": 2}


@pytest.mark.asyncio
async def test_unknown_kid_triggers_single_refetch(http: httpx.AsyncClient, idp: FakeIdp,
                                                   make_token: Callable[..., str], base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http)
    await verifier.verify(make_token(base_claims))
    rotated = generate_rsa_key("key-2")
    idp.keys = [rotated]
    claims = await verifier.verify(make_token(base_claims, key=rotated))
    assert claims["sub"] == "user-1"
    assert idp.requests["jwks"] == 2


@pytest.mark.asyncio
async def test_unknown_kid_flood_rate_limited(http: httpx.AsyncClient, idp: FakeIdp, make_token: Callable[..., str],
                                              base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http)
    await verifier.verify(make_token(base_claims))
    for _ in range(10):
        stranger = generate_rsa_key(uuid.uuid4().hex)
        with pytest.raises(InvalidToken):
            await verifier.verify(make_token(base_claims, key=stranger))
    assert idp.requests["jwks"] <= 2


@pytest.mark.asyncio
async def test_unknown_kid_refetch_allowed_again_after_interval(http: httpx.AsyncClient, idp: FakeIdp,
                                                                make_token: Callable[..., str],
                                                                base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http, min_refetch_interval=60)
    now = [1000.0]
    verifier._clock = lambda: now[0]
    await verifier.verify(make_token(base_claims))
    with pytest.raises(InvalidToken):
        await verifier.verify(make_token(base_claims, key=generate_rsa_key("x1")))
    assert idp.requests["jwks"] == 2
    now[0] += 61
    rotated = generate_rsa_key("key-3")
    idp.keys = [rotated]
    await verifier.verify(make_token(base_claims, key=rotated))
    assert idp.requests["jwks"] == 3


@pytest.mark.asyncio
async def test_missing_kid_with_single_key_accepted(http: httpx.AsyncClient, make_token: Callable[..., str],
                                                    base_claims: dict[str, Any]) -> None:
    claims = await _verifier(http).verify(make_token(base_claims, headers={"kid": None}))
    assert claims["sub"] == "user-1"


@pytest.mark.asyncio
async def test_missing_kid_with_multiple_keys_rejected(http: httpx.AsyncClient, idp: FakeIdp,
                                                       make_token: Callable[..., str], base_claims: dict[str, Any],
                                                       rsa_key: RSAKey) -> None:
    idp.keys = [rsa_key, generate_rsa_key("key-2")]
    verifier = _verifier(http)
    with pytest.raises(InvalidToken):
        await verifier.verify(make_token(base_claims, headers={"kid": None}))
    assert idp.requests["jwks"] == 1


@pytest.mark.asyncio
async def test_rsa_key_with_es256_header_rejected(http: httpx.AsyncClient, base_claims: dict[str, Any],
                                                  rsa_key: RSAKey) -> None:
    token = f"{_segment({'alg': 'ES256', 'kid': rsa_key.kid})}.{_segment(base_claims)}.AAAA"
    with pytest.raises(InvalidToken):
        await _verifier(http).verify(token)


@pytest.mark.asyncio
async def test_idp_down_raises_unavailable(http: httpx.AsyncClient, idp: FakeIdp, make_token: Callable[..., str],
                                           base_claims: dict[str, Any]) -> None:
    idp.fail_with = httpx.ConnectError("boom")
    with pytest.raises(IdpUnavailable):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_idp_http_error_raises_unavailable(http: httpx.AsyncClient, idp: FakeIdp,
                                                 make_token: Callable[..., str], base_claims: dict[str, Any]) -> None:
    idp.status_code = 503
    with pytest.raises(IdpUnavailable):
        await _verifier(http).verify(make_token(base_claims))


@pytest.mark.asyncio
async def test_idp_recovers_after_failure(http: httpx.AsyncClient, idp: FakeIdp, make_token: Callable[..., str],
                                          base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http, failure_backoff=5)
    now = [1000.0]
    verifier._clock = lambda: now[0]
    idp.fail_with = httpx.ConnectError("boom")
    with pytest.raises(IdpUnavailable):
        await verifier.verify(make_token(base_claims))
    idp.fail_with = None
    # within the backoff window: fail fast, no new fetch
    with pytest.raises(IdpUnavailable):
        await verifier.verify(make_token(base_claims))
    assert idp.requests["metadata"] == 1
    now[0] += 6
    claims = await verifier.verify(make_token(base_claims))
    assert claims["sub"] == "user-1"
    assert idp.requests["metadata"] == 2


@pytest.mark.asyncio
async def test_refresh_failure_keeps_serving_cached_keys(
        http: httpx.AsyncClient, idp: FakeIdp, make_token: Callable[..., str], base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http, cache_seconds=100, failure_backoff=5, max_stale_seconds=1000)
    now = [1000.0]
    verifier._clock = lambda: now[0]
    token = make_token(base_claims)
    await verifier.verify(token)
    now[0] += 200
    idp.fail_with = httpx.ConnectError("boom")
    claims = await verifier.verify(token)
    assert claims["sub"] == "user-1"
    # within the backoff window: still served, no new fetch
    await verifier.verify(token)
    assert idp.requests["metadata"] == 2


@pytest.mark.asyncio
async def test_refresh_retried_after_backoff_while_stale(
        http: httpx.AsyncClient, idp: FakeIdp, make_token: Callable[..., str], base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http, cache_seconds=100, failure_backoff=5, max_stale_seconds=1000)
    now = [1000.0]
    verifier._clock = lambda: now[0]
    token = make_token(base_claims)
    await verifier.verify(token)
    now[0] += 200
    idp.fail_with = httpx.ConnectError("boom")
    await verifier.verify(token)
    assert idp.requests["metadata"] == 2
    idp.fail_with = None
    now[0] += 6
    await verifier.verify(token)
    assert idp.requests["metadata"] == 3
    # recovered: fresh again, no further fetch
    await verifier.verify(token)
    assert idp.requests["metadata"] == 3


@pytest.mark.asyncio
async def test_stale_keys_expire_after_max_stale(http: httpx.AsyncClient, idp: FakeIdp,
                                                 make_token: Callable[..., str], base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http, cache_seconds=100, failure_backoff=5, max_stale_seconds=1000)
    now = [1000.0]
    verifier._clock = lambda: now[0]
    token = make_token(base_claims)
    await verifier.verify(token)
    idp.fail_with = httpx.ConnectError("boom")
    now[0] += 1099
    await verifier.verify(token)  # still inside cache + max_stale
    now[0] += 2  # 1101 > 1100
    with pytest.raises(IdpUnavailable):
        await verifier.verify(token)
    # also during the failure backoff window
    with pytest.raises(IdpUnavailable):
        await verifier.verify(token)


@pytest.mark.asyncio
async def test_stale_keys_serve_concurrent_waiters_with_one_fetch(
    http: httpx.AsyncClient, idp: FakeIdp, make_token: Callable[..., str], base_claims: dict[str, Any]
) -> None:
    verifier = _verifier(http, cache_seconds=100, max_stale_seconds=1000)
    now = [1000.0]
    verifier._clock = lambda: now[0]
    token = make_token(base_claims)
    await verifier.verify(token)
    now[0] += 200
    idp.fail_with = httpx.ConnectError("boom")
    idp.delay = 0.2
    results = await asyncio.gather(*(verifier.verify(token) for _ in range(10)))
    assert all(r["sub"] == "user-1" for r in results)
    assert idp.requests["metadata"] == 2


@pytest.mark.asyncio
async def test_failed_refresh_fails_fast_for_concurrent_waiters(http: httpx.AsyncClient, idp: FakeIdp,
                                                                make_token: Callable[..., str],
                                                                base_claims: dict[str, Any]) -> None:
    verifier = _verifier(http)
    idp.fail_with = httpx.ConnectError("boom")
    idp.delay = 0.3
    token = make_token(base_claims)
    loop = asyncio.get_running_loop()
    started = loop.time()
    results = await asyncio.gather(
        *(verifier.verify(token) for _ in range(10)), return_exceptions=True
    )
    elapsed = loop.time() - started
    assert all(isinstance(r, IdpUnavailable) for r in results)
    assert idp.requests["metadata"] == 1
    assert elapsed < 1.0


@pytest.mark.parametrize("audience", ["", "   ", None, 123])
def test_empty_or_non_str_audience_refused(audience: str | int | None) -> None:
    with pytest.raises(ValueError):
        TokenVerifier(METADATA_URL, audience, httpx.AsyncClient())


def test_current_user_from_claims_missing_claims() -> None:
    user = CurrentUser.from_claims({"sub": "u1"}, roles_claim="roles", teams_claim="teams")
    assert user.id == "u1"
    assert user.name is None
    assert user.email is None
    assert user.roles == ()
    assert user.teams == ()
    assert user.permissions == frozenset()


def test_current_user_from_claims_non_list_claims() -> None:
    user = CurrentUser.from_claims(
        {"sub": "u1", "roles": "admin", "teams": {"t": 1}}, roles_claim="roles", teams_claim="teams"
    )
    assert user.roles == ()
    assert user.teams == ()
    assert user.permissions == frozenset()


def test_current_user_from_claims_resolves_permissions() -> None:
    user = CurrentUser.from_claims(
        {
            "sub": "u1",
            "preferred_username": "jdoe",
            "email": "j@x.test",
            "groups": ["handout"],
            "my_teams": ["t1"],
        },
        roles_claim="groups",
        teams_claim="my_teams",
    )
    assert user.name == "jdoe"
    assert user.email == "j@x.test"
    assert user.roles == ("handout",)
    assert user.teams == ("t1",)
    assert user.permissions == resolve_permissions(["handout"])
    assert user.has(Permission.RESERVATION_HANDOUT, Permission.RESERVATION_RETURN)
    assert not user.has(Permission.RESERVATION_HANDOUT, Permission.ITEM_EDIT)


def test_current_user_name_prefers_name_claim() -> None:
    user = CurrentUser.from_claims(
        {"sub": "u1", "name": "Jane Doe", "preferred_username": "jdoe"}, "roles", "teams"
    )
    assert user.name == "Jane Doe"


def test_current_user_is_frozen() -> None:
    user = CurrentUser.from_claims({"sub": "u1"}, "roles", "teams")
    with pytest.raises(Exception):
        user.id = "u2"  # type: ignore[misc]
