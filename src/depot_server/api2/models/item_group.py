from datetime import timedelta
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class PsaCategory(StrEnum):
    NONE = "none"
    CAT_1 = "cat_1"
    CAT_2 = "cat_2"
    CAT_3 = "cat_3"


class ItemGroupPending(BaseModel):
    name: str
    description: str
    manufacturer: str | None = Field(default=None)
    model: str | None = Field(default=None)
    enforce_exact_item: bool = Field(default=False)
    id_prefix: str | None = Field(default=None)
    max_lifespan: timedelta | None = Field(default=None)
    max_usage_span: timedelta | None = Field(default=None)
    psa_category: PsaCategory = Field(default=PsaCategory.NONE)
    data: dict[Any, Any] | None = Field(default=None)
    parent: UUID | None = Field(default=None)


class ItemGroup(ItemGroupPending):
    id: UUID
    group_children: list[UUID] | Literal["NotRequested"] = Field(default="NotRequested")
