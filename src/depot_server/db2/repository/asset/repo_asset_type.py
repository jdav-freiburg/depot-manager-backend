from depot_server.db2.models import AssetType
from depot_server.db2.repository.base import BaseRepo


class AssetTypeRepo(BaseRepo):
    Db_type = AssetType

    @classmethod
    async def get_by_name(cls, name: str) -> AssetType | None:
        return await cls.Db_type.get_or_none(name=name)
