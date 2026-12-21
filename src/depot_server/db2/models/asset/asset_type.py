from tortoise import fields
from tortoise.models import Model

from .enums import Visibility


class AssetType(Model):
    """
    Asset Type Model:
    represents the kind and intended use of an asset.
    This is not an enum, since the possible types should be alterable by
    the user during the use of the application.
    This gets seeded from the config.
    """

    class Meta:
        table: str = "depot_asset_type"

    id = fields.UUIDField(primary_key=True)
    name = fields.CharField(max_length=255, unique=True)
    description = fields.TextField()
    default_visibility = fields.CharEnumField(Visibility, default=Visibility.MEMBER, db_default=Visibility.MEMBER,
                                               max_length=20)
