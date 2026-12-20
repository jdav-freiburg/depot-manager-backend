"""Local dev entry point: the prod app with simulated authentication. Never shipped."""
import logging

from depot_server.api import app
from depot_server.auth import get_current_user
from depot_server.auth.directory import DirectoryUser, InMemoryDirectory, set_user_directory
from depot_server.devtools.sim import (
    DEV_USER_EMAIL,
    DEV_USER_ID,
    DEV_USER_NAME,
    simulated_user,
)

logger = logging.getLogger(__name__)

app.dependency_overrides[get_current_user] = simulated_user
set_user_directory(
    InMemoryDirectory([DirectoryUser(id=DEV_USER_ID, name=DEV_USER_NAME, email=DEV_USER_EMAIL)])
)
logger.warning('AUTH SIMULATION ACTIVE – never use in production')

__all__ = ['app']
