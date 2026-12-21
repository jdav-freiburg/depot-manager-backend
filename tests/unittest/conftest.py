import pytest_asyncio
from tortoise import Tortoise


@pytest_asyncio.fixture(scope="function")
async def tortoise_db():
    await Tortoise.init(db_url="sqlite://:memory:", modules={"depot": ["depot_server.db2.models"]})
    await Tortoise.generate_schemas()
    yield
    await Tortoise.close_connections()
