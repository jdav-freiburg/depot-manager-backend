import logging
from uuid import uuid4

from depot_server.config.config import AssetsConfig
from depot_server.db2.models.asset.enums import Visibility
from depot_server.db2.repository.asset.repo_asset_type import AssetTypeRepo
from depot_server.db2.repository.asset.repo_mimetype import MimeTypeRepo

logger = logging.getLogger(__name__)


async def seed_asset_catalog(cfg: AssetsConfig) -> None:
    """
    Upserts the asset types and allowed mime types from the config into the DB.
    Entries that exist only in the DB are kept, but logged as a warning.
    """
    for type_cfg in cfg.types:
        visibility = Visibility(type_cfg.default_visibility)
        existing = await AssetTypeRepo.get_by_name(type_cfg.name)
        if existing is None:
            await AssetTypeRepo.create(id=uuid4(), name=type_cfg.name, description=type_cfg.description,
                                       default_visibility=visibility)
        else:
            existing.description = type_cfg.description
            existing.default_visibility = visibility
            await AssetTypeRepo.save(existing)

    for mime_cfg in cfg.mime_types:
        existing_mime = await MimeTypeRepo.get_by_mime(mime_cfg.mime)
        if existing_mime is None:
            await MimeTypeRepo.create(mime=mime_cfg.mime, description=mime_cfg.description,
                                      preview=mime_cfg.preview)
        else:
            existing_mime.description = mime_cfg.description
            existing_mime.preview = mime_cfg.preview
            await MimeTypeRepo.save(existing_mime)

    configured_types = {t.name for t in cfg.types}
    for db_type in await AssetTypeRepo.get_all():
        if db_type.name not in configured_types:
            logger.warning("Asset type '%s' exists in the database but not in the config; keeping it", db_type.name)

    configured_mimes = {m.mime for m in cfg.mime_types}
    for db_mime in await MimeTypeRepo.get_all():
        if db_mime.mime not in configured_mimes:
            logger.warning("Mime type '%s' exists in the database but not in the config; keeping it", db_mime.mime)
