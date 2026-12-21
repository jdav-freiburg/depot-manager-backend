"""Direct Postgres access to verify what the API persisted."""
import asyncpg

# Tables that must survive between tests. The asset catalog is seeded once at backend startup
# (lifespan) and nothing reseeds it. It has no FKs to other tables, so TRUNCATE ... CASCADE
# on the remaining tables never reaches it (depot_asset references it, not vice versa).
KEEP_TABLES = {"tortoise_migrations", "depot_asset_type", "depot_allowed_mimetype"}


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


async def connect(dsn: str) -> asyncpg.Connection:
    return await asyncpg.connect(dsn)


async def truncate_all(conn: asyncpg.Connection) -> None:
    """Empty every table in the public schema except the migration bookkeeping."""
    rows = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    tables = [r["tablename"] for r in rows if r["tablename"] not in KEEP_TABLES]
    if tables:
        await conn.execute(f"TRUNCATE {', '.join(_quote(t) for t in tables)} RESTART IDENTITY CASCADE")
