import logging

import pytest

from depot_server.api import check_startup_config
from depot_server.auth.directory import InMemoryDirectory, set_user_directory
from depot_server.config.config import DirectoryConfig


class _Cfg:
    def __init__(self, directory_type: str, debug: bool = False):
        self.debug = debug
        self.directory = DirectoryConfig(
            type=directory_type, authentik={'base_url': 'http://x', 'token': 't'}
        )


@pytest.fixture(autouse=True)
def _reset_directory():
    set_user_directory(None)
    yield
    set_user_directory(None)


def test_memory_directory_fails_startup():
    with pytest.raises(RuntimeError, match="memory"):
        check_startup_config(_Cfg('memory'))


def test_memory_directory_ok_when_overridden():
    set_user_directory(InMemoryDirectory())
    check_startup_config(_Cfg('memory'))


def test_authentik_directory_ok(caplog):
    with caplog.at_level(logging.WARNING, logger='Depot'):
        check_startup_config(_Cfg('authentik'))
    assert not caplog.records


def test_debug_still_warns(caplog):
    with caplog.at_level(logging.WARNING, logger='Depot'):
        check_startup_config(_Cfg('authentik', debug=True))
    assert any('debug mode' in r.message and r.levelno == logging.WARNING for r in caplog.records)
