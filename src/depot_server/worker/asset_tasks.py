import logging

from depot_server.config import config
from depot_server.logic.assets import lifecycle
from depot_server.logic.assets.storage import LocalStorage
from depot_server.worker import runtime
from celery import shared_task

_logger = logging.getLogger(__name__)


@shared_task(name="asset.sweep_unreferenced")
def sweep_unreferenced() -> int:
    count = runtime.run(lambda: lifecycle.sweep_unreferenced(config.assets))
    _logger.info("asset.sweep_unreferenced: binned %d asset(s)", count)
    return count


@shared_task(name="asset.purge_bin")
def purge_bin() -> int:
    storage = LocalStorage(config.assets.storage_path)
    count = runtime.run(lambda: lifecycle.purge_bin(storage, config.assets))
    _logger.info("asset.purge_bin: purged %d asset(s)", count)
    return count
