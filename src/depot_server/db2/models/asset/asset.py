from uuid import UUID

from tortoise import fields
from tortoise.models import Model

from .asset_type import AssetType
from .enums import PreviewStatus, Visibility
from .mime_type import AllowedMimeType


class Asset(Model):
    class Meta:
        table: str = "depot_asset"

    id = fields.UUIDField(primary_key=True, unique=True)

    # RESTRICT -> When trying to delete the mimetype of this Asset, it won't be allowed. Deleting the mimetype
    # will only be possible when no asset uses it. Null for external (link) assets.
    mime: fields.ForeignKeyNullableRelation[AllowedMimeType] = fields.ForeignKeyField(
        to=AllowedMimeType, on_delete=fields.RESTRICT, null=True,
        description="The mime type of the asset", related_name="assets")
    mime_id: str | None

    asset_type: fields.ForeignKeyRelation[AssetType] = fields.ForeignKeyField(
        to=AssetType, on_delete=fields.RESTRICT, null=False,
        description="The type of the asset", related_name="assets")
    asset_type_id: UUID

    visibility = fields.CharEnumField(Visibility, default=Visibility.MEMBER, db_default=Visibility.MEMBER,
                                      max_length=20,
                                      description="Who may read the asset")

    created_by = fields.CharField(max_length=255, null=False, description="The user id who created the asset")
    created_at = fields.DatetimeField(null=False, description="The timestamp when the asset was created")
    updated_by = fields.CharField(max_length=255, null=False, description="The user id who updated the asset")
    updated_at = fields.DatetimeField(null=False, description="The timestamp when the asset was last updated")

    # file://<asset_id>/<sha256> (relative to storage_path) or an external http(s) URL
    uri = fields.TextField(null=False, description="The URI of the asset. Prepend assets on the filesystem")
    description = fields.TextField(null=True, description="The description of the asset")
    original_filename = fields.TextField(null=True, description="The filename as uploaded")
    size = fields.BigIntField(null=True, description="The size of the file in bytes")

    # sha256 of the file; null for external assets
    hash_ = fields.TextField(null=True, description="The sha256 of the asset")

    deleted_at = fields.DatetimeField(null=True, description="When the asset was moved to the bin")
    released_at = fields.DatetimeField(null=True, description="When the asset lost its last reference")

    preview_status = fields.CharEnumField(PreviewStatus, default=PreviewStatus.NONE, db_default=PreviewStatus.NONE,
                                          max_length=20,
                                          description="State of the preview generation")
    preview_uri = fields.TextField(null=True, description="The URI of the preview")

    replaced_uri = fields.TextField(null=True, description="URI of the previous file after a replace")
    replaced_hash = fields.TextField(null=True, description="sha256 of the previous file")
    replaced_mime = fields.TextField(null=True, description="Mime type of the previous file")
    replaced_filename = fields.TextField(null=True, description="Filename of the previous file")
    replaced_size = fields.BigIntField(null=True, description="Size of the previous file")
    replaced_at = fields.DatetimeField(null=True, description="When the file was last replaced")
