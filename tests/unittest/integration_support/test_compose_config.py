from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]  # no stubs installed (types-PyYAML is not a dependency)

from depot_server.config.base import load_config
from depot_server.config.config import Config

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / "tests" / "integration" / "docker-compose.yaml"
PACKAGED_CONFIG = ROOT / "src" / "depot_server" / "config.yaml"


def _compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text())


def test_compose_env_yields_valid_config(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _compose()["services"]["backend"]["environment"]
    for key, value in env.items():
        monkeypatch.setenv(key, str(value))

    config = load_config(Config, config_file=str(PACKAGED_CONFIG))

    assert config.db.engine == "postgresql"
    assert config.db.host == "postgres"
    assert config.mail.host == "mailpit"
    assert config.mail.port == 1025
    assert config.oauth2.server_metadata_url == "http://fake-idp:8080/.well-known/openid-configuration"
    assert config.oauth2.client_id == "depot-it"


def test_compose_has_no_auth_bypass() -> None:
    for name, service in _compose()["services"].items():
        env = service.get("environment") or {}
        if isinstance(env, list):
            env = dict(e.split("=", 1) for e in env)
        assert "NO_AUTH" not in env, name
        assert "API_CONFIG_FILE" not in env, name
