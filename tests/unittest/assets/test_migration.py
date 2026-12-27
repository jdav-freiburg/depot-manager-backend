"""Migration 0005 on tables that already hold rows."""
from pathlib import Path

import pytest
from tortoise import Tortoise
from tortoise.migrations.api.migrate import migrate
from tortoise.migrations.api.sqlmigrate import sqlmigrate

from depot_server.config.config import DbConfig

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.filterwarnings("ignore:`pk` is deprecated:DeprecationWarning"),  # older migrations
]


async def test_existing_rows_get_defaults(tmp_path: Path) -> None:
    cfg = DbConfig(engine="sqlite", database=str(tmp_path / "db.sqlite")).to_tortoise_config()
    try:
        await migrate(config=cfg, target="depot.0004_item_group")
        conn = Tortoise.get_connection("default")
        await conn.execute_script("""
            INSERT INTO depot_allowed_mimetype (mime, description) VALUES ('application/pdf', 'd');
            INSERT INTO depot_asset_type (id, name, description) VALUES ('t', 'gal', 'd');
            INSERT INTO depot_asset (id, mime_id, asset_type_id, created_by, created_at, updated_by, updated_at,
                                     uri, hash_)
            VALUES ('a', 'application/pdf', 't', 'u', '2025-01-01', 'u', '2025-01-01', 'file://x', 'h');
        """)
        await Tortoise.close_connections()
        await migrate(config=cfg)
        conn = Tortoise.get_connection("default")
        [asset] = await conn.execute_query_dict("SELECT visibility, preview_status FROM depot_asset")
        assert (asset["visibility"], asset["preview_status"]) == ("member", "none")
        [kind] = await conn.execute_query_dict("SELECT default_visibility FROM depot_asset_type")
        assert kind["default_visibility"] == "member"
        [mime] = await conn.execute_query_dict("SELECT preview FROM depot_allowed_mimetype")
        assert not mime["preview"]
    finally:
        await Tortoise.close_connections()


async def test_postgres_not_null_columns_have_default() -> None:
    """PostgreSQL rejects ADD COLUMN ... NOT NULL without DEFAULT on a table with rows."""
    cfg = DbConfig(engine="postgresql", host="h", username="u", password="p",
                   database="d").to_tortoise_config()
    try:
        statements = await sqlmigrate(config=cfg, app_label="depot", migration_name="0005_asset_server")
    finally:
        await Tortoise.close_connections()
    added = [s for s in statements if "ADD COLUMN" in s and "NOT NULL" in s]
    assert len(added) == 4 and all("DEFAULT" in s for s in added)
