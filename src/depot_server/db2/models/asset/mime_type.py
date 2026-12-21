from tortoise import fields
from tortoise.models import Model


class AllowedMimeType(Model):
    class Meta:
        table: str = "depot_allowed_mimetype"

    mime = fields.data.CharField(null=False, primary_key=True, max_length=50)
    description = fields.data.TextField()
    preview = fields.data.BooleanField(default=False, db_default=False)
