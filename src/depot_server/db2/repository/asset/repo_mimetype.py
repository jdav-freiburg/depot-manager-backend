from depot_server.db2.models.asset.mime_type import AllowedMimeType
from depot_server.db2.repository.base import BaseRepo


class MimeTypeRepo(BaseRepo):
    Db_type = AllowedMimeType

    @classmethod
    async def get_by_mime(cls, mime: str) -> AllowedMimeType | None:
        return await cls.Db_type.get_or_none(mime=mime)
