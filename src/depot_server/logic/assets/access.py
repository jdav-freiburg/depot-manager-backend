from depot_server.auth import CurrentUser, Permission
from depot_server.db2.models import Asset
from depot_server.db2.models.asset.enums import Visibility


def can_read(user: CurrentUser, asset: Asset) -> bool:
    """Internal assets need ASSET_READ_INTERNAL; member assets are readable by any user."""
    if asset.visibility == Visibility.INTERNAL:
        return user.has(Permission.ASSET_READ_INTERNAL)
    return True


def readable_visibilities(user: CurrentUser) -> set[Visibility]:
    if user.has(Permission.ASSET_READ_INTERNAL):
        return {Visibility.MEMBER, Visibility.INTERNAL}
    return {Visibility.MEMBER}
