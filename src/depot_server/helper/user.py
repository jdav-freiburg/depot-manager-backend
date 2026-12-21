import logging

from depot_server.auth.directory import DirectoryUnavailable, get_user_directory


logger = logging.getLogger(__name__)


async def resolve_user_id_to_name(user_id: str) -> str:
    """Directory name of the user, or the id itself if unknown / directory unavailable."""
    try:
        user = await get_user_directory().get_user(user_id)
    except DirectoryUnavailable as exc:
        logger.warning("User directory unavailable, using id as name: %s", exc)
        return user_id
    return user.name if user is not None else user_id
