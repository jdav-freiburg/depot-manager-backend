"""User directory backed by the Authentik admin API (``/api/v3/core/users/``)."""

import logging
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx

from depot_server.config.config import AuthentikDirectoryConfig

from .base import DirectoryUnavailable, DirectoryUser

logger = logging.getLogger(__name__)

_MAX_PAGES = 1000


class AuthentikDirectory:
    def __init__(self, cfg: AuthentikDirectoryConfig, http: httpx.AsyncClient) -> None:
        self._cfg = cfg
        self._http = http
        self._url = cfg.base_url.rstrip('/') + '/api/v3/core/users/'
        self._clock: Callable[[], float] = time.monotonic
        self._list: tuple[float, list[DirectoryUser]] | None = None
        self._by_id: dict[str, tuple[float, DirectoryUser]] = {}
        self._misses: dict[str, float] = {}

    def _fresh(self, at: float) -> bool:
        return self._clock() - at < self._cfg.cache_seconds

    async def _fetch_page(self, params: dict[str, Any]) -> dict[str, Any]:  # Any: query params / JSON response
        try:
            resp = await self._http.get(
                self._url,
                params=params,
                headers={'Authorization': f'Bearer {self._cfg.token}'},
            )
        except httpx.HTTPError as e:
            raise DirectoryUnavailable(
                f'Authentik request failed: {type(e).__name__}'
            ) from e
        if resp.status_code in (401, 403):
            raise DirectoryUnavailable(
                f'Authentik rejected the request ({resp.status_code}): '
                'check directory token'
            )
        if resp.status_code >= 400:
            raise DirectoryUnavailable(
                f'Authentik returned HTTP {resp.status_code}'
            )
        try:
            data = resp.json()
        except ValueError as e:
            raise DirectoryUnavailable('Authentik returned invalid JSON') from e
        if (
            not isinstance(data, dict)
            or not isinstance(data.get('results'), list)
            or not isinstance(data.get('pagination', {}), dict)
        ):
            raise DirectoryUnavailable('Authentik returned an unexpected response')
        return data

    async def _fetch_all(self, extra: dict[str, Any]) -> list[DirectoryUser]:
        users: list[DirectoryUser] = []
        page = 1
        for _ in range(_MAX_PAGES):
            data = await self._fetch_page({'is_active': 'true', **extra, 'page': page})
            for entry in data['results']:
                user = self._map(entry)
                if user is not None:
                    users.append(user)
            nxt = data.get('pagination', {}).get('next')
            if not nxt or not isinstance(nxt, int):
                return users
            page = nxt
        raise DirectoryUnavailable('Authentik pagination did not terminate')

    def _map(self, entry: object) -> DirectoryUser | None:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get('uuid'), str)
            or not entry['uuid']
        ):
            logger.debug('Skipping Authentik user entry without uuid')
            return None
        attrs = entry.get('attributes')
        settings = attrs.get('settings') if isinstance(attrs, dict) else None
        locale = settings.get('locale') if isinstance(settings, dict) else None
        roles: list[str] = []
        teams: list[str] = []
        groups = entry.get('groups_obj')
        for g in groups if isinstance(groups, list) else []:
            name = g.get('name') if isinstance(g, dict) else None
            if not isinstance(name, str):
                continue
            if name.startswith(self._cfg.role_group_prefix):
                roles.append(name[len(self._cfg.role_group_prefix):])
            elif name.startswith(self._cfg.team_group_prefix):
                teams.append(name[len(self._cfg.team_group_prefix):])

        def text(key: str) -> str | None:
            v = entry.get(key)
            return v if isinstance(v, str) and v else None

        return DirectoryUser(
            id=entry['uuid'],
            name=text('name') or text('username') or entry['uuid'],
            email=text('email'),
            locale=locale if isinstance(locale, str) and locale else 'en_us',
            roles=tuple(roles),
            teams=tuple(teams),
        )

    async def list_users(self) -> list[DirectoryUser]:
        if self._list is not None and self._fresh(self._list[0]):
            return list(self._list[1])
        users = await self._fetch_all({})
        now = self._clock()
        self._list = (now, users)
        self._by_id = {u.id: (now, u) for u in users}
        self._misses.clear()
        return list(users)

    async def get_user(self, user_id: str) -> DirectoryUser | None:
        try:
            user_id = str(uuid.UUID(user_id))
        except (ValueError, AttributeError, TypeError):
            return None
        cached = self._by_id.get(user_id)
        if cached is not None and self._fresh(cached[0]):
            return cached[1]
        if self._list is not None and self._fresh(self._list[0]):
            return None  # fresh full list is authoritative
        missed = self._misses.get(user_id)
        if missed is not None:
            if self._fresh(missed):
                return None
            del self._misses[user_id]
        users = await self._fetch_all({'uuid': user_id})
        user = next((u for u in users if u.id == user_id), None)
        if user is not None:
            self._by_id[user_id] = (self._clock(), user)
        else:
            self._misses = {k: t for k, t in self._misses.items() if self._fresh(t)}
            self._misses[user_id] = self._clock()
        return user
