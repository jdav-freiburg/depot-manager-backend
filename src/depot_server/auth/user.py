from collections.abc import Mapping
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict

from depot_server.auth.permissions import Permission, resolve_permissions


def _str_list_claim(claims: Mapping[str, Any], name: str) -> tuple[str, ...]:
    """Read a list-of-strings claim; missing or non-list → empty, non-str items dropped."""
    value = claims.get(name)
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _opt_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


class CurrentUser(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    id: str
    name: str | None = None
    email: str | None = None
    roles: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    permissions: frozenset[Permission] = frozenset()

    def has(self, *perms: Permission) -> bool:
        """True if the user holds all of ``perms``."""
        return all(p in self.permissions for p in perms)

    @classmethod
    def from_claims(
        cls, claims: Mapping[str, Any], roles_claim: str, teams_claim: str
    ) -> "CurrentUser":
        roles = _str_list_claim(claims, roles_claim)
        return cls(
            id=claims["sub"],
            name=_opt_str(claims.get("name")) or _opt_str(claims.get("preferred_username")),
            email=_opt_str(claims.get("email")),
            roles=roles,
            teams=_str_list_claim(claims, teams_claim),
            permissions=resolve_permissions(roles),
        )
