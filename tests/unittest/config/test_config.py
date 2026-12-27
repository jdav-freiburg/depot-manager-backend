from pydantic import ValidationError
import pytest

from depot_server.config.config import Config
from depot_server.config.config import DirectoryConfig, OAuth2ClientConfig


def test_audience_falls_back_to_client_id() -> None:
    cfg = OAuth2ClientConfig(server_metadata_url='x', client_id='abc')
    assert cfg.effective_audience == 'abc'


def test_audience_explicit() -> None:
    cfg = OAuth2ClientConfig(server_metadata_url='x', client_id='abc', audience='aud1')
    assert cfg.effective_audience == 'aud1'


def test_claim_name_defaults() -> None:
    cfg = OAuth2ClientConfig(server_metadata_url='x', client_id='abc')
    assert cfg.roles_claim == 'roles'
    assert cfg.teams_claim == 'teams'


def test_authentik_directory_requires_settings() -> None:
    with pytest.raises(ValidationError):
        DirectoryConfig(type='authentik')


def test_memory_directory_needs_no_settings() -> None:
    cfg = DirectoryConfig(type='memory')
    assert cfg.authentik is None


def test_authentik_block_not_validated_for_memory_directory() -> None:
    cfg = DirectoryConfig(type='memory', authentik={'base_url': '', 'token': ''})
    assert cfg.type == 'memory'


@pytest.mark.parametrize('block', [
    {'base_url': '', 'token': 't'},
    {'base_url': 'http://x', 'token': ''},
    {'base_url': '', 'token': ''},
])
def test_authentik_directory_rejects_empty_base_url_or_token(block: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        DirectoryConfig(type='authentik', authentik=block)


def test_authentik_directory_with_settings_ok() -> None:
    cfg = DirectoryConfig(type='authentik', authentik={'base_url': 'http://x', 'token': 't'})
    assert cfg.authentik.base_url == 'http://x'


def test_empty_client_id_rejected() -> None:
    with pytest.raises(ValidationError):
        OAuth2ClientConfig(server_metadata_url='x', client_id='')


def test_empty_audience_still_falls_back_to_nonempty_client_id() -> None:
    cfg = OAuth2ClientConfig(server_metadata_url='x', client_id='abc', audience='')
    assert cfg.effective_audience == 'abc'


def _packaged(monkeypatch: pytest.MonkeyPatch, **env: str) -> Config:
    import os
    for k in list(os.environ):
        if k.lower().startswith('api_config_'):
            monkeypatch.delenv(k)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from depot_server.config.base import load_config
    from depot_server.config.config import Config
    return load_config(Config)


def test_packaged_defaults_load_with_memory_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _packaged(monkeypatch)
    assert cfg.directory.type == 'memory'
    assert cfg.oauth2.roles_claim == 'roles'


def test_single_env_vars_override_new_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _packaged(
        monkeypatch,
        API_CONFIG_OAUTH2_AUDIENCE='aud1',
        API_CONFIG_OAUTH2_ROLES_CLAIM='groups',
        API_CONFIG_OAUTH2_TEAMS_CLAIM='tms',
        API_CONFIG_DIRECTORY_TYPE='authentik',
        API_CONFIG_DIRECTORY_AUTHENTIK_BASE_URL='https://auth.example',
        API_CONFIG_DIRECTORY_AUTHENTIK_TOKEN='tok',
        API_CONFIG_DIRECTORY_AUTHENTIK_CACHE_SECONDS='5',
        API_CONFIG_DIRECTORY_AUTHENTIK_ROLE_GROUP_PREFIX='r-',
    )
    assert cfg.oauth2.effective_audience == 'aud1'
    assert (cfg.oauth2.roles_claim, cfg.oauth2.teams_claim) == ('groups', 'tms')
    assert cfg.directory.type == 'authentik'
    a = cfg.directory.authentik
    assert (a.base_url, a.token, a.cache_seconds, a.role_group_prefix) == ('https://auth.example', 'tok', 5, 'r-')


def test_authentik_type_without_base_url_token_env_fails_at_load(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError):
        _packaged(monkeypatch, API_CONFIG_DIRECTORY_TYPE='authentik')


def test_packaged_config_debug_off(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _packaged(monkeypatch)
    assert cfg.debug is False


def test_packaged_config_has_asset_defaults() -> None:
    from depot_server.config import config as cfg
    assert cfg.assets.max_upload_mb == 50
    assert cfg.assets.bin_retention_days == 30
    assert cfg.assets.unreferenced_grace_hours == 24
    types = {t.name: t.default_visibility for t in cfg.assets.types}
    assert types["inspection_instruction"] == "internal" and types["item_image"] == "member"
    assert {m.mime for m in cfg.assets.mime_types if m.preview} == {"image/jpeg", "image/png", "image/webp"}
