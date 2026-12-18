from .base import load_config
from .config import Config

config = load_config(Config)

# Tortoise config derived from the loaded app config (used by the `tortoise` CLI, see pyproject.toml).
TORTOISE_ORM = config.db.to_tortoise_config()
