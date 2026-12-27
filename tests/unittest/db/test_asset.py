"""AssetRepo against the in-memory test database (real queries, no mocks)."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from tortoise.exceptions import DoesNotExist

from depot_server.db2.models import Asset, StorageLocation
from depot_server.db2.models.asset.enums import PreviewStatus, Visibility
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.db2.repository.base import ItemNotFound

from .conftest import MakeAsset, MakeItem

pytestmark = pytest.mark.asyncio

T0 = datetime(2030, 1, 10, 12, 0, tzinfo=timezone.utc)
CUTOFF = T0
OLD = T0 - timedelta(days=1)  # before the cutoff
NEW = T0 + timedelta(days=1)  # after the cutoff


async def _reload(asset: Asset) -> Asset:
    row = await Asset.get_or_none(id=asset.id)
    assert row is not None
    return row


# ---- single-row lookups ----

async def test_get_live_and_get_any(make_asset: MakeAsset) -> None:
    live, binned = await make_asset(), await make_asset(deleted_at=OLD)

    assert (await AssetRepo.get_live(live.id)) is not None
    assert await AssetRepo.get_live(binned.id) is None
    assert await AssetRepo.get_live(uuid4()) is None
    assert (await AssetRepo.get_any(binned.id)) is not None
    assert (await AssetRepo.get_any(live.id)) is not None
    assert await AssetRepo.get_any(uuid4()) is None


async def test_find_live_by_hash_ignores_binned(make_asset: MakeAsset) -> None:
    binned = await make_asset(hash_="h1", deleted_at=OLD)
    assert await AssetRepo.find_live_by_hash("h1") is None

    live = await make_asset(hash_="h1")
    found = await AssetRepo.find_live_by_hash("h1")

    assert found is not None and found.id == live.id and found.id != binned.id
    assert await AssetRepo.find_live_by_hash("other") is None


async def test_find_live_by_uri_ignores_binned(make_asset: MakeAsset) -> None:
    await make_asset(uri="https://example.org/a", hash_=None, deleted_at=OLD)
    assert await AssetRepo.find_live_by_uri("https://example.org/a") is None

    live = await make_asset(uri="https://example.org/a", hash_=None)
    found = await AssetRepo.find_live_by_uri("https://example.org/a")

    assert found is not None and found.id == live.id
    assert await AssetRepo.find_live_by_uri("https://example.org/b") is None


# ---- update_live ----

async def test_update_live_writes_values_and_mirrors_them(make_asset: MakeAsset) -> None:
    asset = await make_asset(description="old")

    assert await AssetRepo.update_live(asset, description="new", visibility=Visibility.INTERNAL) is True

    assert (asset.description, asset.visibility) == ("new", Visibility.INTERNAL)
    row = await _reload(asset)
    assert (row.description, row.visibility) == ("new", Visibility.INTERNAL)


async def test_update_live_on_binned_asset_changes_nothing(make_asset: MakeAsset) -> None:
    asset = await make_asset(description="old", deleted_at=OLD)

    assert await AssetRepo.update_live(asset, description="new") is False

    assert asset.description == "old"  # not mirrored on failure
    assert (await _reload(asset)).description == "old"


async def test_update_live_conditions_match(make_asset: MakeAsset) -> None:
    asset = await make_asset(hash_="h1")

    assert await AssetRepo.update_live(asset, {"hash_": "h1"}, description="matched") is True

    assert (await _reload(asset)).description == "matched"


async def test_update_live_conditions_do_not_match(make_asset: MakeAsset) -> None:
    asset = await make_asset(hash_="h1", description="old")

    assert await AssetRepo.update_live(asset, {"hash_": "changed-meanwhile"}, description="new") is False

    assert asset.description == "old"
    assert (await _reload(asset)).description == "old"


async def test_update_live_unknown_row_is_false(make_asset: MakeAsset) -> None:
    ghost = Asset(id=uuid4())

    assert await AssetRepo.update_live(ghost, description="x") is False


async def test_update_live_writes_only_given_columns(make_asset: MakeAsset) -> None:
    """A stale object must not revert a column that another writer (e.g. the worker) changed."""
    stale = await make_asset(description="old")
    assert stale.preview_status == PreviewStatus.NONE
    await Asset.filter(id=stale.id).update(preview_status=PreviewStatus.READY, preview_uri="file://x/p.webp")

    assert await AssetRepo.update_live(stale, description="new") is True

    row = await _reload(stale)
    assert row.description == "new"
    assert (row.preview_status, row.preview_uri) == (PreviewStatus.READY, "file://x/p.webp")


# ---- set_preview_if_hash ----

async def test_set_preview_if_hash_matches(make_asset: MakeAsset) -> None:
    asset = await make_asset(hash_="h1")

    assert await AssetRepo.set_preview_if_hash(asset.id, "h1", PreviewStatus.READY, "file://x/p.webp") is True

    row = await _reload(asset)
    assert (row.preview_status, row.preview_uri) == (PreviewStatus.READY, "file://x/p.webp")


async def test_set_preview_if_hash_can_clear_uri(make_asset: MakeAsset) -> None:
    asset = await make_asset(hash_="h1", preview_status=PreviewStatus.READY, preview_uri="file://x/p.webp")

    assert await AssetRepo.set_preview_if_hash(asset.id, "h1", PreviewStatus.FAILED, None) is True

    row = await _reload(asset)
    assert (row.preview_status, row.preview_uri) == (PreviewStatus.FAILED, None)


async def test_set_preview_if_hash_wrong_hash_is_no_match(make_asset: MakeAsset) -> None:
    """The file was replaced while the preview was generated."""
    asset = await make_asset(hash_="new-hash", preview_status=PreviewStatus.PENDING)

    assert await AssetRepo.set_preview_if_hash(asset.id, "old-hash", PreviewStatus.READY, "file://x/p.webp") is False

    row = await _reload(asset)
    assert (row.preview_status, row.preview_uri) == (PreviewStatus.PENDING, None)


async def test_set_preview_if_hash_binned_or_missing_is_no_match(make_asset: MakeAsset) -> None:
    binned = await make_asset(hash_="h1", deleted_at=OLD, preview_status=PreviewStatus.PENDING)

    assert await AssetRepo.set_preview_if_hash(binned.id, "h1", PreviewStatus.READY, "u") is False
    assert (await _reload(binned)).preview_status == PreviewStatus.PENDING
    assert await AssetRepo.set_preview_if_hash(uuid4(), "h1", PreviewStatus.READY, "u") is False


# ---- restore_binned ----

async def test_restore_binned_clears_deleted_at_and_mirrors(make_asset: MakeAsset) -> None:
    asset = await make_asset(deleted_at=OLD, released_at=OLD)

    assert await AssetRepo.restore_binned(asset, NEW) is True

    assert asset.deleted_at is None and asset.released_at == NEW
    row = await _reload(asset)
    assert row.deleted_at is None and row.released_at == NEW


async def test_restore_binned_keeps_references_marker_none(make_asset: MakeAsset) -> None:
    asset = await make_asset(deleted_at=OLD, released_at=OLD)

    assert await AssetRepo.restore_binned(asset, None) is True

    assert (await _reload(asset)).released_at is None


async def test_restore_binned_live_asset_is_no_match(make_asset: MakeAsset) -> None:
    asset = await make_asset(released_at=OLD)

    assert await AssetRepo.restore_binned(asset, NEW) is False

    assert asset.released_at == OLD  # not mirrored
    assert (await _reload(asset)).released_at == OLD


async def test_restore_binned_purged_meanwhile_is_no_match(make_asset: MakeAsset) -> None:
    asset = await make_asset(deleted_at=OLD)
    await Asset.filter(id=asset.id).delete()

    assert await AssetRepo.restore_binned(asset, NEW) is False
    assert asset.deleted_at == OLD


# ---- bin_released ----

async def test_bin_released_bins_asset_released_before_cutoff(make_asset: MakeAsset) -> None:
    asset = await make_asset(released_at=OLD)

    assert await AssetRepo.bin_released(asset.id, NEW, CUTOFF) is True

    assert (await _reload(asset)).deleted_at == NEW


@pytest.mark.parametrize("released_at", [NEW, CUTOFF, None])
async def test_bin_released_no_match_when_not_released_before_cutoff(
        make_asset: MakeAsset, released_at: datetime | None) -> None:
    asset = await make_asset(released_at=released_at)

    assert await AssetRepo.bin_released(asset.id, NEW, CUTOFF) is False

    assert (await _reload(asset)).deleted_at is None


async def test_bin_released_no_match_when_already_binned_or_missing(make_asset: MakeAsset) -> None:
    asset = await make_asset(released_at=OLD, deleted_at=OLD)

    assert await AssetRepo.bin_released(asset.id, NEW, CUTOFF) is False
    assert (await _reload(asset)).deleted_at == OLD  # not overwritten
    assert await AssetRepo.bin_released(uuid4(), NEW, CUTOFF) is False


# ---- delete_binned ----

async def test_delete_binned_deletes_row_binned_before_cutoff(make_asset: MakeAsset) -> None:
    asset = await make_asset(deleted_at=OLD)

    assert await AssetRepo.delete_binned(asset.id, CUTOFF) is True

    assert await Asset.filter(id=asset.id).count() == 0


@pytest.mark.parametrize("deleted_at", [NEW, CUTOFF, None])
async def test_delete_binned_no_match_when_live_or_binned_too_recently(
        make_asset: MakeAsset, deleted_at: datetime | None) -> None:
    asset = await make_asset(deleted_at=deleted_at)

    assert await AssetRepo.delete_binned(asset.id, CUTOFF) is False

    assert await Asset.filter(id=asset.id).count() == 1


async def test_delete_binned_missing_row_is_false(tortoise_db: None) -> None:
    assert await AssetRepo.delete_binned(uuid4(), CUTOFF) is False


# ---- clear_replaced ----

def _replaced(at: datetime, uri: str = "file://x/old") -> dict[str, object]:
    return {"replaced_uri": uri, "replaced_hash": "oldhash", "replaced_mime": "application/pdf",
            "replaced_filename": "old.pdf", "replaced_size": 12, "replaced_at": at}


async def test_clear_replaced_forgets_old_file(make_asset: MakeAsset) -> None:
    asset = await make_asset(**_replaced(OLD))

    assert await AssetRepo.clear_replaced(asset.id, "file://x/old", CUTOFF) is True

    row = await _reload(asset)
    assert (row.replaced_uri, row.replaced_hash, row.replaced_mime) == (None, None, None)
    assert (row.replaced_filename, row.replaced_size, row.replaced_at) == (None, None, None)


async def test_clear_replaced_keeps_current_file_columns(make_asset: MakeAsset) -> None:
    asset = await make_asset(hash_="current", uri="file://x/current", **_replaced(OLD))

    await AssetRepo.clear_replaced(asset.id, "file://x/old", CUTOFF)

    row = await _reload(asset)
    assert (row.hash_, row.uri) == ("current", "file://x/current")


async def test_clear_replaced_other_uri_is_no_match(make_asset: MakeAsset) -> None:
    """The file was replaced again after the list was built."""
    asset = await make_asset(**_replaced(OLD, uri="file://x/newer"))

    assert await AssetRepo.clear_replaced(asset.id, "file://x/old", CUTOFF) is False

    assert (await _reload(asset)).replaced_uri == "file://x/newer"


@pytest.mark.parametrize("replaced_at", [NEW, CUTOFF])
async def test_clear_replaced_too_recent_is_no_match(make_asset: MakeAsset, replaced_at: datetime) -> None:
    asset = await make_asset(**_replaced(replaced_at))

    assert await AssetRepo.clear_replaced(asset.id, "file://x/old", CUTOFF) is False

    assert (await _reload(asset)).replaced_uri == "file://x/old"


async def test_clear_replaced_without_replaced_file_is_no_match(make_asset: MakeAsset) -> None:
    asset = await make_asset()

    assert await AssetRepo.clear_replaced(asset.id, "file://x/old", CUTOFF) is False
    assert await AssetRepo.clear_replaced(uuid4(), "file://x/old", CUTOFF) is False


# ---- references: items and storage locations ----

async def test_link_item_is_idempotent_and_listed_both_ways(make_asset: MakeAsset, make_item: MakeItem) -> None:
    asset, item = await make_asset(), await make_item()

    await AssetRepo.link_item(asset, item)
    await AssetRepo.link_item(asset, item)

    assert await AssetRepo.item_ids(asset.id) == [item.id]
    assert await AssetRepo.item_asset_ids(item.id) == [asset.id]


async def test_unlink_item_removes_only_that_link(make_asset: MakeAsset, make_item: MakeItem) -> None:
    asset, other_asset = await make_asset(), await make_asset()
    item, other_item = await make_item(), await make_item()
    for a, i in ((asset, item), (asset, other_item), (other_asset, item)):
        await AssetRepo.link_item(a, i)

    await AssetRepo.unlink_item(asset, item)

    assert await AssetRepo.item_ids(asset.id) == [other_item.id]
    assert await AssetRepo.item_asset_ids(item.id) == [other_asset.id]


async def test_unlink_item_never_linked_is_harmless(make_asset: MakeAsset, make_item: MakeItem) -> None:
    asset, item = await make_asset(), await make_item()

    await AssetRepo.unlink_item(asset, item)

    assert await AssetRepo.item_ids(asset.id) == []


async def test_item_ids_and_item_asset_ids_empty(make_asset: MakeAsset, make_item: MakeItem) -> None:
    asset, item = await make_asset(), await make_item()

    assert await AssetRepo.item_ids(asset.id) == []
    assert await AssetRepo.item_asset_ids(item.id) == []


async def test_location_ids_lists_locations_using_asset_as_map(make_asset: MakeAsset) -> None:
    asset, other = await make_asset(), await make_asset()
    loc1 = await StorageLocation.create(id=uuid4(), name="l1", map_asset=asset)
    loc2 = await StorageLocation.create(id=uuid4(), name="l2", map_asset=asset)
    await StorageLocation.create(id=uuid4(), name="l3", map_asset=other)
    await StorageLocation.create(id=uuid4(), name="l4")

    assert sorted(await AssetRepo.location_ids(asset.id)) == sorted([loc1.id, loc2.id])
    assert await AssetRepo.location_ids(uuid4()) == []


async def test_unlink_all_clears_items_and_location_maps(make_asset: MakeAsset, make_item: MakeItem) -> None:
    asset, other = await make_asset(), await make_asset()
    item1, item2 = await make_item(), await make_item()
    for i in (item1, item2):
        await AssetRepo.link_item(asset, i)
    await AssetRepo.link_item(other, item1)
    loc = await StorageLocation.create(id=uuid4(), name="l1", map_asset=asset)
    other_loc = await StorageLocation.create(id=uuid4(), name="l2", map_asset=other)

    await AssetRepo.unlink_all(asset.id)

    assert await AssetRepo.item_ids(asset.id) == []
    assert await AssetRepo.location_ids(asset.id) == []
    assert (await StorageLocation.get(id=loc.id)).map_asset_id is None  # type: ignore[attr-defined]
    # the other asset keeps its references
    assert await AssetRepo.item_ids(other.id) == [item1.id]
    assert await AssetRepo.location_ids(other.id) == [other_loc.id]


async def test_unlink_all_without_references_and_unknown_asset(make_asset: MakeAsset) -> None:
    asset = await make_asset()

    await AssetRepo.unlink_all(asset.id)  # nothing to do

    with pytest.raises(DoesNotExist):  # the row has to exist
        await AssetRepo.unlink_all(uuid4())


# ---- list_filtered ----

ALL = {Visibility.MEMBER, Visibility.INTERNAL}


async def test_list_filtered_without_visibilities_is_empty(make_asset: MakeAsset) -> None:
    await make_asset()

    assert await AssetRepo.list_filtered(set(), None, None, None, False, 50, 0) == ([], 0)


async def test_list_filtered_visibility_filters_rows_and_total(make_asset: MakeAsset) -> None:
    member = await make_asset(visibility=Visibility.MEMBER)
    await make_asset(visibility=Visibility.INTERNAL)

    rows, total = await AssetRepo.list_filtered({Visibility.MEMBER}, None, None, None, False, 50, 0)
    assert [r.id for r in rows] == [member.id] and total == 1  # internal assets are not even counted

    rows, total = await AssetRepo.list_filtered(ALL, None, None, None, False, 50, 0)
    assert len(rows) == 2 and total == 2

    rows, total = await AssetRepo.list_filtered({Visibility.INTERNAL}, None, None, None, False, 50, 0)
    assert len(rows) == 1 and rows[0].visibility == Visibility.INTERNAL and total == 1


async def test_list_filtered_deleted_flag_selects_live_or_binned(make_asset: MakeAsset) -> None:
    live, binned = await make_asset(), await make_asset(deleted_at=OLD)

    rows, total = await AssetRepo.list_filtered(ALL, None, None, None, False, 50, 0)
    assert [r.id for r in rows] == [live.id] and total == 1
    rows, total = await AssetRepo.list_filtered(ALL, None, None, None, True, 50, 0)
    assert [r.id for r in rows] == [binned.id] and total == 1


async def test_list_filtered_by_asset_type_name(make_asset: MakeAsset) -> None:
    gal = await make_asset(asset_type="gal")
    await make_asset(asset_type="map")

    rows, total = await AssetRepo.list_filtered(ALL, "gal", None, None, False, 50, 0)

    assert [r.id for r in rows] == [gal.id] and total == 1
    assert await AssetRepo.list_filtered(ALL, "unknown", None, None, False, 50, 0) == ([], 0)


async def test_list_filtered_by_item(make_asset: MakeAsset, make_item: MakeItem) -> None:
    linked, unlinked = await make_asset(), await make_asset()
    item, other = await make_item(), await make_item()
    await AssetRepo.link_item(linked, item)

    rows, total = await AssetRepo.list_filtered(ALL, None, item.id, None, False, 50, 0)
    assert [r.id for r in rows] == [linked.id] and total == 1
    assert await AssetRepo.list_filtered(ALL, None, other.id, None, False, 50, 0) == ([], 0)
    assert unlinked.id not in [r.id for r in rows]


async def test_list_filtered_search_matches_description_and_filename_case_insensitively(
        make_asset: MakeAsset) -> None:
    by_description = await make_asset(description="Alpha rope")
    by_filename = await make_asset(original_filename="ALPHA-manual.pdf")
    await make_asset(description="beta", original_filename="beta.pdf")
    await make_asset()  # no description or filename at all

    rows, total = await AssetRepo.list_filtered(ALL, None, None, "alpha", False, 50, 0)

    assert {r.id for r in rows} == {by_description.id, by_filename.id} and total == 2


async def test_list_filtered_combines_filters(make_asset: MakeAsset) -> None:
    hit = await make_asset(asset_type="gal", description="rope", visibility=Visibility.MEMBER)
    await make_asset(asset_type="map", description="rope")
    await make_asset(asset_type="gal", description="other")
    await make_asset(asset_type="gal", description="rope", visibility=Visibility.INTERNAL)

    rows, total = await AssetRepo.list_filtered({Visibility.MEMBER}, "gal", None, "rope", False, 50, 0)

    assert [r.id for r in rows] == [hit.id] and total == 1


async def test_list_filtered_orders_newest_first_with_id_tiebreak(make_asset: MakeAsset) -> None:
    oldest = await make_asset(created_at=T0 - timedelta(days=2))
    newest = await make_asset(created_at=T0)
    tie_a = await make_asset(created_at=T0 - timedelta(days=1))
    tie_b = await make_asset(created_at=T0 - timedelta(days=1))
    tie_first, tie_second = sorted([tie_a, tie_b], key=lambda a: a.id)

    rows, _ = await AssetRepo.list_filtered(ALL, None, None, None, False, 50, 0)

    assert [r.id for r in rows] == [newest.id, tie_first.id, tie_second.id, oldest.id]


async def test_list_filtered_pagination_total_is_independent_of_page(make_asset: MakeAsset) -> None:
    created = [await make_asset(created_at=T0 - timedelta(days=i)) for i in range(5)]  # newest first

    page1, total1 = await AssetRepo.list_filtered(ALL, None, None, None, False, 2, 0)
    page2, total2 = await AssetRepo.list_filtered(ALL, None, None, None, False, 2, 2)
    page3, total3 = await AssetRepo.list_filtered(ALL, None, None, None, False, 2, 4)
    beyond, total4 = await AssetRepo.list_filtered(ALL, None, None, None, False, 2, 10)

    assert [r.id for r in page1] == [a.id for a in created[0:2]]
    assert [r.id for r in page2] == [a.id for a in created[2:4]]
    assert [r.id for r in page3] == [created[4].id]
    assert beyond == []
    assert total1 == total2 == total3 == total4 == 5


# ---- list_*_before ----

async def test_list_released_before(make_asset: MakeAsset) -> None:
    hit = await make_asset(released_at=OLD)
    await make_asset(released_at=NEW)
    await make_asset(released_at=CUTOFF)  # strictly before
    await make_asset()  # still referenced
    await make_asset(released_at=OLD, deleted_at=OLD)  # already binned

    assert [a.id for a in await AssetRepo.list_released_before(CUTOFF)] == [hit.id]


async def test_list_binned_before(make_asset: MakeAsset) -> None:
    hit = await make_asset(deleted_at=OLD)
    await make_asset(deleted_at=NEW)
    await make_asset(deleted_at=CUTOFF)  # strictly before
    await make_asset()  # live

    assert [a.id for a in await AssetRepo.list_binned_before(CUTOFF)] == [hit.id]


async def test_list_replaced_before(make_asset: MakeAsset) -> None:
    hit = await make_asset(**_replaced(OLD))
    await make_asset(**_replaced(NEW))
    await make_asset(**_replaced(CUTOFF))  # strictly before
    await make_asset()  # nothing replaced
    await make_asset(deleted_at=OLD, **_replaced(OLD))  # binned assets are purged as a whole instead

    assert [a.id for a in await AssetRepo.list_replaced_before(CUTOFF)] == [hit.id]


async def test_list_queries_are_empty_without_rows(tortoise_db: None) -> None:
    assert await AssetRepo.list_released_before(CUTOFF) == []
    assert await AssetRepo.list_binned_before(CUTOFF) == []
    assert await AssetRepo.list_replaced_before(CUTOFF) == []


# ---- inherited BaseRepo behaviour on the asset model ----

async def test_base_delete_missing_asset_raises(tortoise_db: None) -> None:
    with pytest.raises(ItemNotFound):
        await AssetRepo.delete_by_id(uuid4())
