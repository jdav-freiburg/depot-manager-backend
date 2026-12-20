from typing import Optional

import httpx

from depot_server.config import config

from .base import DirectoryUnavailable, DirectoryUser, UserDirectory
from .memory import InMemoryDirectory

__all__ = [
    'DirectoryUnavailable',
    'DirectoryUser',
    'InMemoryDirectory',
    'UserDirectory',
    'get_user_directory',
    'is_user_directory_overridden',
    'set_user_directory',
]

_directory: Optional[UserDirectory] = None
_overridden: bool = False


def get_user_directory() -> UserDirectory:
    global _directory
    if _directory is None:
        cfg = config.directory
        if cfg.type == 'authentik':
            from .authentik import AuthentikDirectory

            assert cfg.authentik is not None
            _directory = AuthentikDirectory(cfg.authentik, httpx.AsyncClient(timeout=10))
        else:
            _directory = InMemoryDirectory()
    return _directory


def set_user_directory(directory: Optional[UserDirectory]) -> None:
    global _directory, _overridden
    _directory = directory
    _overridden = directory is not None


def is_user_directory_overridden() -> bool:
    return _overridden
