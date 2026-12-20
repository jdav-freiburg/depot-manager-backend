import pytest

from depot_server.auth import Permission
from depot_server.devtools.sim import simulated_user


def test_default_superuser(monkeypatch):
    monkeypatch.delenv('DEPOT_DEV_ROLES', raising=False)
    monkeypatch.delenv('DEPOT_DEV_TEAMS', raising=False)
    user = simulated_user(None)
    assert user.id == 'dev-user'
    assert Permission.ITEM_DELETE in user.permissions
    assert user.teams == ()


def test_header_switches_roles(monkeypatch):
    monkeypatch.delenv('DEPOT_DEV_ROLES', raising=False)
    user = simulated_user('handout')
    assert user.roles == ('handout',)
    assert Permission.ITEM_EDIT not in user.permissions


def test_header_parsing_is_robust(monkeypatch):
    monkeypatch.delenv('DEPOT_DEV_ROLES', raising=False)
    user = simulated_user(' handout , ,nonsense,')
    assert user.roles == ('handout', 'nonsense')
    assert Permission.ITEM_EDIT not in user.permissions


def test_env_default_roles(monkeypatch):
    monkeypatch.setenv('DEPOT_DEV_ROLES', 'handout')
    monkeypatch.setenv('DEPOT_DEV_TEAMS', 'a, b')
    user = simulated_user(None)
    assert user.roles == ('handout',)
    assert user.teams == ('a', 'b')
    assert Permission.ITEM_EDIT not in user.permissions


def test_header_beats_env(monkeypatch):
    monkeypatch.setenv('DEPOT_DEV_ROLES', 'handout')
    assert Permission.ITEM_DELETE in simulated_user('admin').permissions


@pytest.mark.parametrize('header', ['', ' , '])
def test_empty_header_falls_back_to_default(monkeypatch, header):
    monkeypatch.delenv('DEPOT_DEV_ROLES', raising=False)
    assert Permission.ITEM_DELETE in simulated_user(header).permissions
