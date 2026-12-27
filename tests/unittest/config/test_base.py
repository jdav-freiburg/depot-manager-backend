from pathlib import Path

from pydantic import BaseModel
import pytest

from depot_server.config.base import load_config


class _Cfg(BaseModel):
    a: int = 0


def test_load_config_ignores_config_file_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """API_CONFIG_FILE selects the file; it must not be treated as a setting."""
    cfg = tmp_path / "c.yaml"
    cfg.write_text("a: 1\n")
    monkeypatch.setenv("API_CONFIG_FILE", str(cfg))
    assert load_config(_Cfg, str(cfg)).a == 1
