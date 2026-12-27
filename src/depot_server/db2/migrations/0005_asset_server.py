from typing import TYPE_CHECKING

from tortoise import migrations
from tortoise.migrations import operations as ops
from depot_server.db2.models.asset.enums import PreviewStatus, Visibility
from tortoise.fields.base import OnDelete
from tortoise import fields

if TYPE_CHECKING:
    from tortoise.migrations.schema_editor import BaseSchemaEditor
    from tortoise.migrations.schema_generator.state import State


class AlterUserIdField(ops.AlterField):
    """UUID -> varchar(255) for the user id columns.

    Tortoise cannot alter a column type automatically. SQLite stores both as text, so only
    PostgreSQL needs a real ALTER (existing UUIDs are cast to their text form).
    """

    async def _alter(self, state_editor: 'BaseSchemaEditor | None', to_type: str, using: str) -> None:
        if state_editor is None or state_editor.DIALECT != 'postgres':
            return
        await state_editor._run_sql(
            f'ALTER TABLE "depot_asset" ALTER COLUMN "{self.name}" TYPE {to_type} USING "{self.name}"::{using}'
        )

    async def database_forward(self, app_label: str, old_state: 'State', new_state: 'State',
                               state_editor: 'BaseSchemaEditor | None' = None) -> None:
        await self._alter(state_editor, 'VARCHAR(255)', 'text')

    async def database_backward(self, app_label: str, old_state: 'State', new_state: 'State',
                                state_editor: 'BaseSchemaEditor | None' = None) -> None:
        await self._alter(state_editor, 'UUID', 'uuid')


class Migration(migrations.Migration):
    dependencies: list[tuple[str, str]] = [('depot', '0004_item_group')]

    initial: bool = False

    operations: list[ops.Operation] = [
        ops.AddField(
            model_name='AllowedMimeType',
            name='preview',
            field=fields.BooleanField(default=False, db_default=False),
        ),
        AlterUserIdField(
            model_name='Asset',
            name='created_by',
            field=fields.CharField(description='The user id who created the asset', max_length=255),
        ),
        ops.AlterField(
            model_name='Asset',
            name='hash_',
            field=fields.TextField(null=True, description='The sha256 of the asset', unique=False),
        ),
        ops.AlterField(
            model_name='Asset',
            name='mime',
            field=fields.ForeignKeyField(
                'depot.AllowedMimeType',
                source_field='mime_id',
                null=True,
                description='The mime type of the asset',
                db_constraint=True,
                to_field='mime',
                related_name='assets',
                on_delete=OnDelete.RESTRICT,
            ),
        ),
        AlterUserIdField(
            model_name='Asset',
            name='updated_by',
            field=fields.CharField(description='The user id who updated the asset', max_length=255),
        ),
        ops.AddField(
            model_name='Asset',
            name='deleted_at',
            field=fields.DatetimeField(
                null=True,
                description='When the asset was moved to the bin',
                auto_now=False,
                auto_now_add=False,
            ),
        ),
        ops.AddField(
            model_name='Asset',
            name='original_filename',
            field=fields.TextField(null=True, description='The filename as uploaded', unique=False),
        ),
        ops.AddField(
            model_name='Asset',
            name='preview_status',
            field=fields.CharEnumField(  # type: ignore[arg-type]  # stub: CharEnumField() typed as enum
                default=PreviewStatus.NONE,
                db_default=PreviewStatus.NONE,
                description='State of the preview generation',
                enum_type=PreviewStatus,
                max_length=20,
            ),
        ),
        ops.AddField(
            model_name='Asset',
            name='preview_uri',
            field=fields.TextField(null=True, description='The URI of the preview', unique=False),
        ),
        ops.AddField(
            model_name='Asset',
            name='released_at',
            field=fields.DatetimeField(
                null=True,
                description='When the asset lost its last reference',
                auto_now=False,
                auto_now_add=False,
            ),
        ),
        ops.AddField(
            model_name='Asset',
            name='replaced_at',
            field=fields.DatetimeField(
                null=True,
                description='When the file was last replaced',
                auto_now=False,
                auto_now_add=False,
            ),
        ),
        ops.AddField(
            model_name='Asset',
            name='replaced_filename',
            field=fields.TextField(null=True, description='Filename of the previous file', unique=False),
        ),
        ops.AddField(
            model_name='Asset',
            name='replaced_hash',
            field=fields.TextField(null=True, description='sha256 of the previous file', unique=False),
        ),
        ops.AddField(
            model_name='Asset',
            name='replaced_mime',
            field=fields.TextField(null=True, description='Mime type of the previous file', unique=False),
        ),
        ops.AddField(
            model_name='Asset',
            name='replaced_size',
            field=fields.BigIntField(null=True, description='Size of the previous file'),
        ),
        ops.AddField(
            model_name='Asset',
            name='replaced_uri',
            field=fields.TextField(null=True, description='URI of the previous file after a replace', unique=False),
        ),
        ops.AddField(
            model_name='Asset',
            name='size',
            field=fields.BigIntField(null=True, description='The size of the file in bytes'),
        ),
        ops.AddField(
            model_name='Asset',
            name='visibility',
            field=fields.CharEnumField(  # type: ignore[arg-type]  # stub: CharEnumField() typed as enum
                default=Visibility.MEMBER,
                db_default=Visibility.MEMBER,
                description='Who may read the asset',
                enum_type=Visibility,
                max_length=20,
            ),
        ),
        ops.AddField(
            model_name='AssetType',
            name='default_visibility',
            field=fields.CharEnumField(  # type: ignore[arg-type]  # stub: CharEnumField() typed as enum
                default=Visibility.MEMBER,
                db_default=Visibility.MEMBER,
                description='MEMBER: member\nINTERNAL: internal',
                enum_type=Visibility,
                max_length=20,
            ),
        ),
    ]
