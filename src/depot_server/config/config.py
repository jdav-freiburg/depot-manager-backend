from datetime import time
from typing import Optional, List, Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

type Loglevel = Literal['CRITICAL', 'ERROR', 'WARNING', 'INFO', 'DEBUG']


class MongoConfig(BaseModel):
    uri: str = Field(...)

class MailConfig(BaseModel):
    host: str = Field(...)
    port: Optional[int] = None
    sender: str = Field(...)

    ssl: bool = False
    starttls: bool = False
    keyfile: Optional[str] = None
    certfile: Optional[str] = None
    user: Optional[str] = None
    password: Optional[str] = None

class OAuth2ClientConfig(BaseModel):
    server_metadata_url: str
    client_id: str = Field(..., min_length=1)
    client_secret: Optional[str] = None
    audience: str | None = None
    roles_claim: str = 'roles'
    teams_claim: str = 'teams'

    @property
    def effective_audience(self) -> str:
        return self.audience or self.client_id


class AuthentikDirectoryConfig(BaseModel):
    base_url: str = ""
    token: str = ""
    role_group_prefix: str = 'depot-role-'
    team_group_prefix: str = 'depot-team-'
    cache_seconds: int = 60


class DirectoryConfig(BaseModel):
    type: Literal['authentik', 'memory'] = 'authentik'
    authentik: AuthentikDirectoryConfig | None = None

    @model_validator(mode='after')
    def _authentik_requires_settings(self) -> Self:
        if self.type == 'authentik':
            if self.authentik is None:
                raise ValueError("directory.type 'authentik' requires directory.authentik settings")
            if not self.authentik.base_url or not self.authentik.token:
                raise ValueError("directory.authentik.base_url and directory.authentik.token must not be empty")
        return self


class DbConfig(BaseModel):
    engine: str = Field(...)
    host: Optional[str] = None
    port: Optional[int] = Field(default=5432)
    username: Optional[str] = None
    password: Optional[str] = None
    database: str = Field(description="Name of the database or path to sqlite file")

    def to_tortoise_config(self) -> dict[str, Any]:
        if self.engine == 'postgresql':
            connection = f'postgres://{self.username}:{self.password}@{self.host}:{self.port}/{self.database}'
        elif self.engine == 'sqlite':
            connection = f'sqlite://{self.database}'
        else:
            raise ValueError(f"Unsupported database engine: {self.engine}")
        return {
            'connections': {
                'default': connection,
            },
            'apps': {
                'depot': {
                    'models': ['depot_server.db2.models'],
                    'default_connection': 'default',
                    'migrations': 'depot_server.db2.migrations',
                },
            },
        }


class CosmeticsConfig(BaseModel):
    tag_default_color: str = Field(default="#1683E9",
                                   description="Default color for tags in hex format, e.g. #FF0000",
                                   max_length=7)


class AssetTypeConfig(BaseModel):
    name: str
    description: str
    default_visibility: Literal["member", "internal"]  # values of db2 Visibility; not imported (circular)


class MimeTypeConfig(BaseModel):
    mime: str
    description: str
    preview: bool = False


class AssetsConfig(BaseModel):
    storage_path: str
    max_upload_mb: int = 50
    unreferenced_grace_hours: int = 24
    bin_retention_days: int = 30
    types: list[AssetTypeConfig] = Field(default_factory=list)
    mime_types: list[MimeTypeConfig] = Field(default_factory=list)


class CeleryConfig(BaseModel):
    broker_url: str = Field(..., description="Celery broker, e.g. redis://redis:6379/0")


class Config(BaseModel):
    debug: bool = Field(default=False,
                        description="Debug mode: logs a startup warning; never enable in production")
    mongo: MongoConfig = Field(...)
    mail: MailConfig = Field(...)
    oauth2: OAuth2ClientConfig = Field(...)
    directory: DirectoryConfig = Field(...)
    db: DbConfig = Field(...)
    cosmetics: CosmeticsConfig = Field(...)
    assets: AssetsConfig = Field(...)
    celery: CeleryConfig = Field(...)
    frontend_base_url: str = Field(...)
    allow_origins: List[str] = Field(...)
    log_level: Loglevel = Field(default="INFO")

    return_reservation_reminder_cron_time: time = Field(...)

    reservation_code_length: int = Field(...)
    reservation_code_chars: str = Field(...)
    reservation_automatic_return: bool = Field(...)
