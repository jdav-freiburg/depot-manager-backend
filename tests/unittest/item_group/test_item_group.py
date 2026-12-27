from datetime import timedelta
from uuid import uuid4

import pytest

from depot_server.api2.models.item_group import ItemGroup, ItemGroupPending, PsaCategory
from depot_server.db2.models import ItemGroup as DbItemGroup
from depot_server.db2.models.item.item_group import PsaCategory as DbPsaCategory
from depot_server.logic import item_group as item_group_logic
from depot_server.logic.errors import EntityNotFound, InvalidReference

pytestmark = pytest.mark.asyncio


def _pending(**overrides: object) -> ItemGroupPending:
    values: dict[str, object] = {"name": "Group A", "description": "First group"}
    values.update(overrides)
    return ItemGroupPending(**values)  # type: ignore[arg-type]  # keyword dict built from overrides


async def test_get_item_groups_empty(tortoise_db: None) -> None:
    assert await item_group_logic.get_item_groups() == []


async def test_create_item_group_with_defaults(tortoise_db: None) -> None:
    created = await item_group_logic.create_item_group(_pending(id_prefix="GA"))

    assert isinstance(created, ItemGroup)
    assert (created.name, created.description, created.id_prefix) == ("Group A", "First group", "GA")
    assert created.psa_category == PsaCategory.NONE
    assert created.parent is None and created.enforce_exact_item is False
    assert created.max_lifespan is None and created.data is None
    assert (await DbItemGroup.get(id=created.id)).name == "Group A"


async def test_create_item_group_stores_all_fields(tortoise_db: None) -> None:
    created = await item_group_logic.create_item_group(_pending(
        manufacturer="Petzl", model="Grigri", enforce_exact_item=True, id_prefix="GR",
        max_lifespan=timedelta(days=3650), max_usage_span=timedelta(days=14), psa_category=PsaCategory.CAT_3,
        data={"k": "v"}))

    row = await DbItemGroup.get(id=created.id)
    assert (row.manufacturer, row.model, row.enforce_exact_item, row.id_prefix) == ("Petzl", "Grigri", True, "GR")
    assert row.psa_category == DbPsaCategory.CAT_3
    assert row.max_lifespan == timedelta(days=3650) and row.max_usage_span == timedelta(days=14)
    assert row.data == {"k": "v"}
    assert await item_group_logic.get_item_group(created.id) == created
    assert created.psa_category == PsaCategory.CAT_3 and created.max_usage_span == timedelta(days=14)


async def test_create_item_group_with_parent(tortoise_db: None) -> None:
    parent = await item_group_logic.create_item_group(_pending(name="parent"))

    child = await item_group_logic.create_item_group(_pending(name="child", parent=parent.id))

    assert child.parent == parent.id
    assert (await item_group_logic.get_item_group(child.id)).parent == parent.id
    assert (await item_group_logic.get_item_group(parent.id)).parent is None


async def test_create_item_group_unknown_parent_raises_invalid_reference(tortoise_db: None) -> None:
    missing = uuid4()

    with pytest.raises(InvalidReference, match=str(missing)):
        await item_group_logic.create_item_group(_pending(parent=missing))

    assert await DbItemGroup.all().count() == 0


async def test_get_item_groups_lists_all(tortoise_db: None) -> None:
    a = await item_group_logic.create_item_group(_pending(name="a"))
    b = await item_group_logic.create_item_group(_pending(name="b"))

    assert {g.id for g in await item_group_logic.get_item_groups()} == {a.id, b.id}


async def test_get_item_group_unknown_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound, match="ItemGroup not found"):
        await item_group_logic.get_item_group(uuid4())


async def test_update_item_group_replaces_values(tortoise_db: None) -> None:
    created = await item_group_logic.create_item_group(_pending(id_prefix="OLD"))

    updated = await item_group_logic.update_item_group(created.id, _pending(
        name="Updated Group", description="Updated description", id_prefix="UG", psa_category=PsaCategory.CAT_1,
        max_lifespan=timedelta(days=1)))

    assert updated.id == created.id
    assert (updated.name, updated.description, updated.id_prefix) == ("Updated Group", "Updated description", "UG")
    assert updated.psa_category == PsaCategory.CAT_1 and updated.max_lifespan == timedelta(days=1)
    assert (await DbItemGroup.get(id=created.id)).psa_category == DbPsaCategory.CAT_1
    assert await DbItemGroup.all().count() == 1


async def test_update_item_group_can_clear_optional_fields(tortoise_db: None) -> None:
    created = await item_group_logic.create_item_group(_pending(manufacturer="m", max_lifespan=timedelta(days=1)))

    updated = await item_group_logic.update_item_group(created.id, _pending())

    assert updated.manufacturer is None and updated.max_lifespan is None


async def test_update_item_group_with_parent(tortoise_db: None) -> None:
    parent = await item_group_logic.create_item_group(_pending(name="parent"))
    child = await item_group_logic.create_item_group(_pending(name="child"))

    updated = await item_group_logic.update_item_group(child.id, _pending(name="child", parent=parent.id))

    assert updated.parent == parent.id
    assert (await item_group_logic.get_item_group(child.id)).parent == parent.id


async def test_update_item_group_can_clear_parent(tortoise_db: None) -> None:
    parent = await item_group_logic.create_item_group(_pending(name="parent"))
    child = await item_group_logic.create_item_group(_pending(name="child", parent=parent.id))

    updated = await item_group_logic.update_item_group(child.id, _pending(name="child"))

    assert updated.parent is None
    assert (await item_group_logic.get_item_group(child.id)).parent is None


async def test_update_item_group_unknown_parent_raises_invalid_reference(tortoise_db: None) -> None:
    child = await item_group_logic.create_item_group(_pending(name="child"))
    missing = uuid4()

    with pytest.raises(InvalidReference, match=str(missing)):
        await item_group_logic.update_item_group(child.id, _pending(name="child", parent=missing))

    assert (await item_group_logic.get_item_group(child.id)).parent is None


async def test_delete_item_group_removes_row(tortoise_db: None) -> None:
    created = await item_group_logic.create_item_group(_pending())

    await item_group_logic.delete_item_group(created.id)

    with pytest.raises(EntityNotFound):
        await item_group_logic.get_item_group(created.id)


async def test_update_unknown_item_group_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound):
        await item_group_logic.update_item_group(uuid4(), _pending())


async def test_delete_unknown_item_group_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound):
        await item_group_logic.delete_item_group(uuid4())
