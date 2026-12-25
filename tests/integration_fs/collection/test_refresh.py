import os
import shutil
import unicodedata
from pathlib import Path

import pytest

from photree.collection.id import generate_collection_id
from photree.collection.naming import check_collection_naming
from photree.collection.refresh import (
    CollectionRefreshPlan,
    plan_collection_refresh,
    planned_refresh_result,
    refresh_collections,
)
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
    CollectionRefreshResult,
)
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
)
from photree.common.journal import journaling
from photree.foundation.layout import COLLECTIONS_DIR
from photree.gallery.browsable_refresh import refresh_browsable
from tests.testkit import (
    make_gallery,
    make_gallery_album,
    make_gallery_collection,
    make_journal,
    write_file,
)


def _dry_run(gallery: Path) -> CollectionRefreshResult:
    """Return what a dry run of the refresh reports: the plan's result."""
    match plan_collection_refresh(gallery):
        case CollectionRefreshPlan() as plan:
            return planned_refresh_result(plan)
        case refused:
            return refused


def _load_metadata(collection_dir: Path) -> CollectionMetadata:
    metadata = load_collection_metadata(collection_dir)
    assert metadata is not None
    return metadata


def _smart_collection(
    gallery: Path,
    name: str,
    strategy: CollectionStrategy = CollectionStrategy.DATE_RANGE,
) -> tuple[Path, str]:
    return make_gallery_collection(
        gallery,
        name,
        members=CollectionMembers.SMART,
        strategy=strategy,
    )


class TestCollectionNaming:
    def test_invalid_collection_name_stops_refresh_before_any_change(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Canada Trip - Hiking")
        col_dir, _ = make_gallery_collection(gallery, "2024-13 - Foo")

        result = refresh_collections(gallery)

        assert not result.success
        assert [(e.kind, e.path) for e in result.errors] == [
            (CollectionRefreshErrorKind.COLLECTION_NAMING, col_dir),
        ]
        assert result.created == ()
        assert discover_collections(gallery) == [col_dir]

    @pytest.mark.parametrize(
        "series",
        [
            "Canada Trip",
            "Trip (Day 2)",
            "Saint-Jean, QC",
            "Trip [day 2] East",
            "Ünïcödé Trip",
        ],
    )
    def test_implicit_collection_names_pass_the_naming_check(
        self,
        tmp_path: Path,
        series: str,
    ) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, f"2024-07-14 - 01 - {series} - Hiking")
        make_gallery_album(gallery, f"2024-07-16 - 01 - {series} - Kayaking")
        make_gallery_album(gallery, "2024-07-20 - Rest")
        make_gallery_album(gallery, f"2024-08 - {series} - Later")

        result = refresh_collections(gallery)

        assert result.success, result.errors
        assert len(result.created) == 2
        assert [check_collection_naming(name) for name in result.created] == [(), ()]


class TestImplicitCollectionDetection:
    def test_creates_collection_from_album_series(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Canada Trip - Hiking")
        make_gallery_album(gallery, "2024-07-15 - 02 - Canada Trip - Kayaking")

        result = refresh_collections(gallery)
        assert result.success
        assert len(result.created) == 1
        assert "Canada Trip" in result.created[0]

        collections = discover_collections(gallery)
        assert len(collections) == 1
        meta = load_collection_metadata(collections[0])
        assert meta is not None
        assert meta.lifecycle == CollectionLifecycle.IMPLICIT
        assert meta.members == CollectionMembers.SMART
        assert len(meta.albums) == 2

    def test_date_range_for_multiday_series(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Day 1")
        make_gallery_album(gallery, "2024-07-16 - 02 - Trip - Day 2")

        result = refresh_collections(gallery)
        assert result.success
        assert any("2024-07-14--2024-07-16" in name for name in result.created)

    def test_same_date_series(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Morning")
        make_gallery_album(gallery, "2024-07-14 - 02 - Trip - Evening")

        result = refresh_collections(gallery)
        assert result.success
        assert any("2024-07-14 - Trip" in name for name in result.created)

    def test_non_contiguous_series_creates_separate_collections(
        self,
        tmp_path: Path,
    ) -> None:
        """Same series interrupted by another album → two collections."""
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Day 1")
        make_gallery_album(gallery, "2024-07-15 - Beach Day")  # interrupts
        make_gallery_album(gallery, "2024-07-16 - 02 - Trip - Day 2")

        result = refresh_collections(gallery)
        assert result.success
        trip_collections = [n for n in result.created if "Trip" in n]
        assert len(trip_collections) == 2

        collections = discover_collections(gallery)
        trip_cols = [c for c in collections if "Trip" in c.name]
        assert len(trip_cols) == 2
        for col_dir in trip_cols:
            meta = load_collection_metadata(col_dir)
            assert meta is not None
            assert len(meta.albums) == 1

    def test_contiguous_series_creates_single_collection(self, tmp_path: Path) -> None:
        """Same series with no interruption → one collection."""
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Day 1")
        make_gallery_album(gallery, "2024-07-15 - 02 - Trip - Day 2")
        make_gallery_album(gallery, "2024-07-16 - 03 - Trip - Day 3")

        result = refresh_collections(gallery)
        assert result.success
        trip_collections = [n for n in result.created if "Trip" in n]
        assert len(trip_collections) == 1

        collections = discover_collections(gallery)
        trip_cols = [c for c in collections if "Trip" in c.name]
        assert len(trip_cols) == 1
        meta = load_collection_metadata(trip_cols[0])
        assert meta is not None
        assert len(meta.albums) == 3

    def test_series_in_two_unicode_forms_stays_one_collection(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        composed, decomposed = (
            unicodedata.normalize(form, "Camaná") for form in ("NFC", "NFD")
        )
        make_gallery_album(gallery, f"2024-07-14 - {decomposed} - Day 1")
        assert refresh_collections(gallery).success
        [before] = discover_collections(gallery)
        collection_id = _load_metadata(before).id
        make_gallery_album(gallery, f"2024-07-15 - {composed} - Day 2")

        result = refresh_collections(gallery)

        assert result.success
        assert result.created == ()
        [after] = discover_collections(gallery)
        assert _load_metadata(after).id == collection_id
        assert len(_load_metadata(after).albums) == 2

    def test_same_date_runs_in_two_unicode_forms_conflict(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        composed, decomposed = (
            unicodedata.normalize(form, "Camaná") for form in ("NFC", "NFD")
        )
        make_gallery_album(gallery, f"2024-07-14 - 01 - {composed} - A")
        make_gallery_album(gallery, "2024-07-14 - 02 - Beach - B")
        make_gallery_album(gallery, f"2024-07-14 - 03 - {decomposed} - C")

        result = refresh_collections(gallery)

        assert not result.success
        assert result.created == ()

    def test_no_series_no_collection(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Just Hiking")
        make_gallery_album(gallery, "2024-07-15 - Beach Day")

        result = refresh_collections(gallery)
        assert result.success
        assert len(result.created) == 0

    def test_deletes_orphaned_implicit_collection(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        # Create an implicit collection with no matching albums
        col_dir = gallery / COLLECTIONS_DIR / "2024" / "2024-07-14 - Old Trip"
        col_dir.mkdir(parents=True)
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.IMPLICIT,
                strategy=CollectionStrategy.ALBUM_SERIES,
                albums=["nonexistent-id"],
            ),
        )

        # Finder's metadata does not keep the directory alive.
        write_file(col_dir / ".DS_Store")

        result = refresh_collections(gallery)
        assert result.success
        assert len(result.deleted) == 1
        assert result.kept_directories == ()
        assert not col_dir.exists()

    def test_orphaned_collection_keeps_user_files(self, tmp_path: Path) -> None:
        """Regression: the orphan was removed with rmtree, user files and all."""
        gallery = make_gallery(tmp_path)
        col_dir = gallery / COLLECTIONS_DIR / "2024" / "2024-07-14 - Old Trip"
        col_dir.mkdir(parents=True)
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.IMPLICIT,
                strategy=CollectionStrategy.ALBUM_SERIES,
                albums=["nonexistent-id"],
            ),
        )
        write_file(col_dir / "notes.txt", "keep me")

        result = refresh_collections(gallery)

        assert result.deleted == ("2024-07-14 - Old Trip",)
        assert result.kept_directories == ("2024-07-14 - Old Trip",)
        assert [p.name for p in col_dir.iterdir()] == ["notes.txt"]
        assert discover_collections(gallery) == []

    def test_adding_album_preserves_collection_id(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, aid1 = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Day 1")

        refresh_collections(gallery)
        collections = discover_collections(gallery)
        assert len(collections) == 1
        original_id = _load_metadata(collections[0]).id

        # Add another album with same series (extends date range)
        _, aid2 = make_gallery_album(gallery, "2024-07-15 - 02 - Trip - Day 2")

        result = refresh_collections(gallery)
        assert result.success

        collections = discover_collections(gallery)
        assert len(collections) == 1
        meta = load_collection_metadata(collections[0])
        assert meta is not None
        assert sorted(meta.albums) == sorted([aid1, aid2])
        assert meta.id == original_id

    def test_removing_album_preserves_collection_id(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, aid1 = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Day 1")
        album2, _aid2 = make_gallery_album(gallery, "2024-07-15 - 02 - Trip - Day 2")

        refresh_collections(gallery)
        collections = discover_collections(gallery)
        assert len(collections) == 1
        original_id = _load_metadata(collections[0]).id

        shutil.rmtree(album2)

        result = refresh_collections(gallery)
        assert result.success

        collections = discover_collections(gallery)
        assert len(collections) == 1
        meta = load_collection_metadata(collections[0])
        assert meta is not None
        assert meta.albums == [aid1]
        assert meta.id == original_id


class TestImplicitCollectionRename:
    def test_renames_when_all_albums_change_series(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, _aid1 = make_gallery_album(gallery, "2024-07-14 - 01 - Old Name - Day 1")
        _, _aid2 = make_gallery_album(gallery, "2024-07-15 - 02 - Old Name - Day 2")

        refresh_collections(gallery)
        collections = discover_collections(gallery)
        assert len(collections) == 1
        old_id = _load_metadata(collections[0]).id

        album1 = gallery / "albums" / "2024" / "2024-07-14 - 01 - Old Name - Day 1"
        album2 = gallery / "albums" / "2024" / "2024-07-15 - 02 - Old Name - Day 2"
        album1.rename(album1.parent / "2024-07-14 - 01 - New Name - Day 1")
        album2.rename(album2.parent / "2024-07-15 - 02 - New Name - Day 2")

        result = refresh_collections(gallery)
        assert result.success
        assert len(result.renamed) == 1

        collections = discover_collections(gallery)
        assert len(collections) == 1
        meta = _load_metadata(collections[0])
        assert meta.id == old_id

    def test_divergent_series_creates_new_and_keeps_old(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, aid1 = make_gallery_album(gallery, "2024-07-14 - 01 - Original - Day 1")
        album2, aid2 = make_gallery_album(gallery, "2024-07-15 - 02 - Original - Day 2")

        refresh_collections(gallery)
        [original] = discover_collections(gallery)
        original_id = _load_metadata(original).id

        album2.rename(album2.parent / "2024-07-15 - 01 - Other - Day 2")

        result = refresh_collections(gallery)
        assert result.success
        assert result.created == ("2024-07-15 - Other",)
        assert result.deleted == ()
        # The date range in the name shrinks with the membership; the id does not
        # change, so references to the collection survive the split.
        assert result.renamed == (
            ("2024-07-14--2024-07-15 - Original", "2024-07-14 - Original"),
        )

        by_name = {
            col.name: _load_metadata(col) for col in discover_collections(gallery)
        }
        assert by_name.keys() == {"2024-07-14 - Original", "2024-07-15 - Other"}
        assert by_name["2024-07-14 - Original"].id == original_id
        assert by_name["2024-07-14 - Original"].albums == [aid1]
        assert by_name["2024-07-15 - Other"].albums == [aid2]

    def test_album_dropping_series_leaves_collection(self, tmp_path: Path) -> None:
        """Regression: the refresh renamed the album back into the series."""
        gallery = make_gallery(tmp_path)
        _, aid1 = make_gallery_album(gallery, "2024-07-14 - 01 - Original - Day 1")
        album2, _ = make_gallery_album(gallery, "2024-07-15 - 02 - Original - Day 2")

        refresh_collections(gallery)

        album2.rename(album2.parent / "2024-07-15 - Just Day 2")

        result = refresh_collections(gallery)
        assert result.success
        assert result.album_renames == ()
        assert result.renamed == (
            ("2024-07-14--2024-07-15 - Original", "2024-07-14 - Original"),
        )
        assert (album2.parent / "2024-07-15 - Just Day 2").is_dir()

        [collection] = discover_collections(gallery)
        assert _load_metadata(collection).albums == [aid1]


class TestSmartCollectionRefresh:
    def test_materializes_albums_by_date_range(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, aid1 = make_gallery_album(gallery, "2024-07-14 - Trip A")
        _, aid2 = make_gallery_album(gallery, "2024-07-15 - Trip B")
        make_gallery_album(gallery, "2024-08-01 - Unrelated")

        # Create a smart collection covering July
        col_dir = gallery / COLLECTIONS_DIR / "2024" / "2024-07 - July Adventures"
        col_dir.mkdir(parents=True)
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.EXPLICIT,
                strategy=CollectionStrategy.DATE_RANGE,
            ),
        )

        result = refresh_collections(gallery)
        assert result.success

        meta = load_collection_metadata(col_dir)
        assert meta is not None
        assert sorted(meta.albums) == sorted([aid1, aid2])

    def test_smart_includes_sub_collections(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")

        # Create a sub-collection in range
        sub_dir = gallery / COLLECTIONS_DIR / "2024" / "2024-07-14 - Sub"
        sub_dir.mkdir(parents=True)
        sub_meta = CollectionMetadata(
            id=generate_collection_id(),
            members=CollectionMembers.MANUAL,
            lifecycle=CollectionLifecycle.EXPLICIT,
        )
        save_collection_metadata(sub_dir, sub_meta)

        # Create a smart collection covering the same range
        smart_dir = gallery / COLLECTIONS_DIR / "2024" / "2024-07 - Parent"
        smart_dir.mkdir(parents=True)
        save_collection_metadata(
            smart_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.EXPLICIT,
                strategy=CollectionStrategy.DATE_RANGE,
            ),
        )

        refresh_collections(gallery)

        meta = load_collection_metadata(smart_dir)
        assert meta is not None
        assert sub_meta.id in meta.collections

    def test_smart_never_lists_itself(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, cid = _smart_collection(gallery, "2024-07 - July")

        refresh_collections(gallery)

        assert cid not in _load_metadata(col_dir).collections

    def test_public_smart_leaves_out_private_members(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, public_aid = make_gallery_album(gallery, "2024-07-14 - Trip")
        make_gallery_album(gallery, "2024-07-15 - Secret [private]")
        _, public_cid = _smart_collection(gallery, "2024-07-14 - Day")
        _smart_collection(gallery, "2024-07-15 - Night [private]")
        col_dir, _ = _smart_collection(gallery, "2024-07 - July")

        refresh_collections(gallery)

        meta = _load_metadata(col_dir)
        assert (meta.albums, meta.collections) == ([public_aid], [public_cid])

    def test_private_smart_takes_only_private_members(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        _, private_aid = make_gallery_album(gallery, "2024-07-15 - Secret [private]")
        _smart_collection(gallery, "2024-07-14 - Day")
        _, private_cid = _smart_collection(gallery, "2024-07-15 - Night [private]")
        col_dir, _ = _smart_collection(gallery, "2024-07 - July [private]")

        refresh_collections(gallery)

        meta = _load_metadata(col_dir)
        assert (meta.albums, meta.collections) == ([private_aid], [private_cid])

    def test_smart_collections_with_same_range_do_not_contain_each_other(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        highlights_dir, _ = _smart_collection(gallery, "2024 - Highlights")
        family_dir, _ = _smart_collection(gallery, "2024 - Family")
        chapter_dir, _ = _smart_collection(
            gallery,
            "2024 - Year",
            CollectionStrategy.CHAPTER,
        )

        assert refresh_collections(gallery).success

        assert [
            _load_metadata(d).collections
            for d in (highlights_dir, family_dir, chapter_dir)
        ] == [[], [], []]
        assert refresh_browsable(gallery).success

    def test_smart_contains_manual_collection_with_same_range(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        manual_dir, _ = make_gallery_collection(gallery, "2024 - Picks")
        smart_dir, _ = _smart_collection(gallery, "2024 - Highlights")

        refresh_collections(gallery)

        manual_id = _load_metadata(manual_dir).id
        assert _load_metadata(smart_dir).collections == [manual_id]

    def test_smart_leaves_out_manual_collection_listing_it(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        year_dir, year_id = _smart_collection(gallery, "2024 - Year")
        make_gallery_collection(gallery, "2024 - Faves", collections=[year_id])

        assert refresh_collections(gallery).success

        assert _load_metadata(year_dir).collections == []
        assert refresh_browsable(gallery).success

    def test_smart_leaves_out_collection_containing_it_transitively(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        year_dir, year_id = _smart_collection(gallery, "2024 - Year")
        _, misc_id = make_gallery_collection(gallery, "Misc", collections=[year_id])
        make_gallery_collection(gallery, "2024-07 - Faves", collections=[misc_id])
        _, day_id = _smart_collection(gallery, "2024-07-14 - Day")

        assert refresh_collections(gallery).success

        assert _load_metadata(year_dir).collections == [day_id]
        assert refresh_browsable(gallery).success

    def test_wider_smart_keeps_narrower_smart_when_a_manual_closes_the_loop(
        self,
        tmp_path: Path,
    ) -> None:
        # "2024 - Year" is scanned before "2024--2025 - Two Years": the
        # outcome follows the date ranges, not the scan order.
        gallery = make_gallery(tmp_path)
        year_dir, year_id = _smart_collection(gallery, "2024 - Year")
        two_years_dir, two_years_id = _smart_collection(
            gallery,
            "2024--2025 - Two Years",
        )
        make_gallery_collection(gallery, "2024-07 - Faves", collections=[two_years_id])

        assert refresh_collections(gallery).success

        assert _load_metadata(two_years_dir).collections == [year_id]
        assert _load_metadata(year_dir).collections == []
        assert refresh_browsable(gallery).success


def _strip_series_then_convert_back(gallery: Path) -> tuple[Path, CollectionMetadata]:
    """
    Make the gallery's one implicit collection explicit, refresh, then make it implicit.

    Returns the collection and its implicit metadata: the next refresh is the
    one that adds its title back to its members.
    """
    refresh_collections(gallery)
    [col_dir] = discover_collections(gallery)
    implicit = _load_metadata(col_dir)
    save_collection_metadata(
        col_dir,
        implicit.model_copy(
            update={
                "members": CollectionMembers.MANUAL,
                "lifecycle": CollectionLifecycle.EXPLICIT,
                "strategy": CollectionStrategy.IMPORT,
            },
        ),
    )
    assert refresh_collections(gallery).success
    save_collection_metadata(col_dir, implicit)
    return col_dir, implicit


class TestAlbumTitleSync:
    def test_removes_series_from_explicit_collection_members(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, aid = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        make_gallery_collection(gallery, "2024-07-14 - Trip", albums=[aid])

        result = refresh_collections(gallery)
        assert result.success
        assert result.album_renames == (
            ("2024-07-14 - 01 - Trip - Hiking", "2024-07-14 - 01 - Hiking"),
        )

    def test_removes_series_stored_in_another_unicode_form(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        composed, decomposed = (
            unicodedata.normalize(form, "Camaná") for form in ("NFC", "NFD")
        )
        _, album_id = make_gallery_album(gallery, f"2024-07-14 - {decomposed} - Day 1")
        make_gallery_collection(
            gallery,
            f"2024-07-14 - {composed}",
            albums=[album_id],
        )

        result = refresh_collections(gallery)

        assert result.success
        assert (gallery / "albums" / "2024" / "2024-07-14 - Day 1").is_dir()

    def test_keeps_series_of_albums_outside_explicit_collection(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: any explicit collection stripped its title gallery-wide."""
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        make_gallery_collection(gallery, "2019 - Trip", albums=[])

        result = refresh_collections(gallery)
        assert result.success
        assert result.album_renames == ()
        assert result.created == ("2024-07-14 - Trip",)

    def test_adds_series_when_implicit_collection_contains_album(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, aid = make_gallery_album(gallery, "2024-07-14 - Hiking")

        # Create an implicit collection that contains this album
        col_dir = gallery / COLLECTIONS_DIR / "2024" / "2024-07-14 - Trip"
        col_dir.mkdir(parents=True)
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.IMPLICIT,
                strategy=CollectionStrategy.ALBUM_SERIES,
                albums=[aid],
            ),
        )

        result = refresh_collections(gallery)
        assert result.success
        assert len(result.album_renames) == 1
        old, new = result.album_renames[0]
        assert "Trip" not in old
        assert "Trip" in new

    def test_lifecycle_round_trip_strips_then_restores_series(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album1, aid1 = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        album2, aid2 = make_gallery_album(gallery, "2024-07-15 - 02 - Trip - Kayaking")
        refresh_collections(gallery)
        [col_dir] = discover_collections(gallery)
        implicit = _load_metadata(col_dir)

        save_collection_metadata(
            col_dir,
            implicit.model_copy(
                update={
                    "members": CollectionMembers.MANUAL,
                    "lifecycle": CollectionLifecycle.EXPLICIT,
                    "strategy": CollectionStrategy.IMPORT,
                },
            ),
        )
        stripped = refresh_collections(gallery)
        assert stripped.album_renames == (
            (album1.name, "2024-07-14 - 01 - Hiking"),
            (album2.name, "2024-07-15 - 02 - Kayaking"),
        )

        save_collection_metadata(col_dir, implicit)
        restored = refresh_collections(gallery)
        assert restored.success
        assert restored.album_renames == (
            ("2024-07-14 - 01 - Hiking", album1.name),
            ("2024-07-15 - 02 - Kayaking", album2.name),
        )
        assert _load_metadata(col_dir) == implicit
        assert sorted(implicit.albums) == sorted([aid1, aid2])

    def test_dry_run_of_a_restore_leaves_the_collection_unmarked(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        col_dir, implicit = _strip_series_then_convert_back(gallery)

        result = _dry_run(gallery)

        assert result.album_renames == (
            ("2024-07-14 - 01 - Hiking", "2024-07-14 - 01 - Trip - Hiking"),
        )
        assert _load_metadata(col_dir) == implicit


class TestDryRun:
    def test_dry_run_no_changes(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        make_gallery_album(gallery, "2024-07-15 - 02 - Trip - Kayaking")

        result = _dry_run(gallery)
        assert result.success
        assert len(result.created) == 1

        collections = discover_collections(gallery)
        assert len(collections) == 0


class TestDryRunMatchesRealRun:
    def test_dry_run_sees_title_sync_renames(self, tmp_path: Path) -> None:
        """Regression: the dry run re-scanned disk and saw the unstripped series."""
        gallery = make_gallery(tmp_path)
        _, aid1 = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        _, aid2 = make_gallery_album(gallery, "2024-07-15 - 02 - Trip - Kayaking")
        make_gallery_collection(gallery, "2024-07 - Trip", albums=[aid1, aid2])

        dry = _dry_run(gallery)

        assert dry.success
        assert len(dry.album_renames) == 2
        # The explicit collection owns the series: no implicit one is planned.
        assert dry.created == ()

        real = refresh_collections(gallery)
        assert real == dry

    def test_dry_run_smart_stage_sees_planned_collections(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the smart stage re-read the disk, which a dry run left as is."""
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Hiking")
        july = gallery / COLLECTIONS_DIR / "2024" / "2024-07 - July"
        july.mkdir(parents=True)
        save_collection_metadata(
            july,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.EXPLICIT,
                strategy=CollectionStrategy.DATE_RANGE,
            ),
        )
        refresh_collections(gallery)
        # The new series creates an implicit collection inside July's range.
        album.rename(album.parent / "2024-07-14 - 01 - Trip - Hiking")

        dry = _dry_run(gallery)
        real = refresh_collections(gallery)

        assert dry.updated == ("2024-07 - July",)
        assert real == dry


def _move_series_to_2025(gallery: Path) -> None:
    """Create the 2024 Trip series and its collection, then re-date it to 2025."""
    for day in ("14", "15"):
        make_gallery_album(gallery, f"2024-07-{day} - 01 - Trip - Day {day}")
    refresh_collections(gallery)
    albums = gallery / "albums"
    (albums / "2025").mkdir()
    for day in ("14", "15"):
        name = f"07-{day} - 01 - Trip - Day {day}"
        (albums / "2024" / f"2024-{name}").rename(albums / "2025" / f"2025-{name}")


class TestImplicitCollectionMoveFailure:
    def test_failed_move_is_rolled_back_and_reported(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _move_series_to_2025(gallery)
        [col_dir] = discover_collections(gallery)
        col_id = _load_metadata(col_dir).id
        # A file where the 2025 year directory should go makes the move fail.
        write_file(gallery / COLLECTIONS_DIR / "2025")

        result = refresh_collections(gallery)

        assert [(e.kind, e.path, e.stranded) for e in result.errors] == [
            (CollectionRefreshErrorKind.COLLECTION_MOVE_FAILED, col_dir, ()),
        ]
        assert discover_collections(gallery) == [col_dir]
        assert _load_metadata(col_dir).id == col_id

    def test_moves_leave_no_staging_directory_behind(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _move_series_to_2025(gallery)

        result = refresh_collections(gallery)

        assert result.errors == ()
        assert result.renamed
        assert not (gallery / ".photree" / "staging").exists()


class TestRefreshErrors:
    def test_naming_issues_are_carried(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album_dir, _ = make_gallery_album(gallery, "2024-07-14 -  Double Space")

        result = refresh_collections(gallery)

        [error] = result.errors
        assert error.kind is CollectionRefreshErrorKind.ALBUM_NAMING
        assert error.path == album_dir
        assert error.naming_issues

    def test_title_sync_onto_existing_album_is_reported(self, tmp_path: Path) -> None:
        """Regression: the rename raised an OSError traceback."""
        gallery = make_gallery(tmp_path)
        source, aid = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        occupied, _ = make_gallery_album(gallery, "2024-07-14 - 02 - Hiking")
        # Make the stripped name collide with an existing directory.
        stripped = source.parent / "2024-07-14 - 01 - Hiking"
        stripped.mkdir()
        make_gallery_collection(gallery, "2024-07 - Trip", albums=[aid])

        result = refresh_collections(gallery)

        assert result.errors == (
            CollectionRefreshError(
                CollectionRefreshErrorKind.ALBUM_RENAME_CONFLICT,
                path=source,
                target=stripped,
            ),
        )
        assert source.is_dir()
        assert occupied.is_dir()

    def test_same_series_runs_on_same_date_conflict(self, tmp_path: Path) -> None:
        """Regression: series A, B, A on one date built one name twice."""
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Morning")
        make_gallery_album(gallery, "2024-07-14 - 02 - Other - Noon")
        make_gallery_album(gallery, "2024-07-14 - 03 - Trip - Evening")

        result = refresh_collections(gallery)

        assert result.errors == (
            CollectionRefreshError(
                CollectionRefreshErrorKind.SERIES_NAME_CONFLICT,
                name="2024-07-14 - Trip",
            ),
        )
        # Nothing was written: conflicts are detected on the whole plan.
        assert discover_collections(gallery) == []

    def test_series_too_long_for_a_collection_name_is_reported_with_conflicts(
        self,
        tmp_path: Path,
    ) -> None:
        # Each album name fits in 255 bytes; the date range pushes the
        # collection name over it.
        series = "S" * 232
        gallery = make_gallery(tmp_path)
        first, _ = make_gallery_album(gallery, f"2024-07-14 - 01 - {series} - A")
        second, _ = make_gallery_album(gallery, f"2024-07-15 - 01 - {series} - B")
        make_gallery_album(gallery, "2024-08-14 - 01 - Trip - Morning")
        make_gallery_album(gallery, "2024-08-14 - 02 - Other - Noon")
        make_gallery_album(gallery, "2024-08-14 - 03 - Trip - Evening")

        result = refresh_collections(gallery)

        assert result.errors == (
            CollectionRefreshError(
                CollectionRefreshErrorKind.SERIES_NAME_TOO_LONG,
                name=series,
                album_names=(first.name, second.name),
            ),
            CollectionRefreshError(
                CollectionRefreshErrorKind.SERIES_NAME_CONFLICT,
                name="2024-08-14 - Trip",
            ),
        )
        assert discover_collections(gallery) == []

    def test_occupied_target_stops_the_whole_stage(self, tmp_path: Path) -> None:
        """Regression: earlier groups were created and orphans deleted anyway."""
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Alpha - Morning")
        make_gallery_album(gallery, "2024-07-16 - 01 - Beta - Morning")
        occupied = gallery / COLLECTIONS_DIR / "2024" / "2024-07-16 - Beta"
        occupied.mkdir(parents=True)
        orphan = gallery / COLLECTIONS_DIR / "2024" / "2024-06-01 - Gone"
        orphan.mkdir(parents=True)
        save_collection_metadata(
            orphan,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.IMPLICIT,
                strategy=CollectionStrategy.ALBUM_SERIES,
                albums=["nonexistent-id"],
            ),
        )

        result = refresh_collections(gallery)

        assert result.errors == (
            CollectionRefreshError(
                CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS,
                target=occupied,
            ),
        )
        assert result.created == ()
        assert discover_collections(gallery) == [orphan]

    def test_case_only_series_rename(self, tmp_path: Path) -> None:
        """Regression: the collection found itself in its way on APFS."""
        gallery = make_gallery(tmp_path)
        album1, _ = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Morning")
        album2, _ = make_gallery_album(gallery, "2024-07-14 - 02 - Trip - Evening")
        refresh_collections(gallery)
        [before] = discover_collections(gallery)
        before_id = _load_metadata(before).id
        album1.rename(album1.parent / "2024-07-14 - 01 - trip - Morning")
        album2.rename(album2.parent / "2024-07-14 - 02 - trip - Evening")

        result = refresh_collections(gallery)

        assert result.success
        assert result.renamed == (("2024-07-14 - Trip", "2024-07-14 - trip"),)
        [after] = discover_collections(gallery)
        assert after.name == "2024-07-14 - trip"
        assert _load_metadata(after).id == before_id

    def test_uses_injected_collection_id(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        fixed_id = generate_collection_id()

        result = refresh_collections(gallery, new_id=lambda: fixed_id)

        assert result.success
        [col_dir] = discover_collections(gallery)
        meta = load_collection_metadata(col_dir)
        assert meta is not None
        assert meta.id == fixed_id


_ROOT_WRITES_ANYWHERE = pytest.mark.skipif(
    os.geteuid() == 0,
    reason="root writes whatever the permissions",
)


class TestRefreshFilesystemErrors:
    @_ROOT_WRITES_ANYWHERE
    def test_failed_album_rename_undoes_the_renames_before_it(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        done, done_id = make_gallery_album(gallery, "2023-07-14 - 01 - Trip - Hiking")
        stuck, stuck_id = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        make_gallery_collection(gallery, "2023 - Trip", albums=[done_id, stuck_id])
        stuck.parent.chmod(0o500)
        try:
            with journaling(make_journal(tmp_path / "journal")):
                result = refresh_collections(gallery)
        finally:
            stuck.parent.chmod(0o700)

        assert result.album_renames == ()
        [error] = result.errors
        assert error.kind is CollectionRefreshErrorKind.FILESYSTEM_ERROR
        assert error.path == stuck
        assert isinstance(error.cause, PermissionError)
        assert done.is_dir()

    @_ROOT_WRITES_ANYWHERE
    def test_series_restore_that_failed_starts_over_on_the_next_refresh(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the next refresh dropped the members not yet renamed."""
        gallery = make_gallery(tmp_path)
        first, aid1 = make_gallery_album(gallery, "2023-07-14 - 01 - Trip - Hiking")
        second, aid2 = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Diving")
        _, implicit = _strip_series_then_convert_back(gallery)
        stuck_year = second.parent
        stuck_year.chmod(0o500)
        try:
            with journaling(make_journal(tmp_path / "journal")):
                stopped = refresh_collections(gallery)
        finally:
            stuck_year.chmod(0o700)
        assert [e.kind for e in stopped.errors] == [
            CollectionRefreshErrorKind.FILESYSTEM_ERROR,
        ]

        again = refresh_collections(gallery)

        assert again.success
        assert first.is_dir()
        assert second.is_dir()
        [col_dir] = discover_collections(gallery)
        restored = _load_metadata(col_dir)
        assert sorted(restored.albums) == sorted([aid1, aid2])
        assert restored.id == implicit.id

    @_ROOT_WRITES_ANYWHERE
    def test_failed_implicit_collection_creation_reports_the_changes_already_done(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the orphan removed and the collection moved went unlisted."""
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Day 14")
        make_gallery_album(gallery, "2024-07-15 - 01 - Trip - Day 15")
        refresh_collections(gallery)
        [old_dir] = discover_collections(gallery)
        orphan_dir, _ = make_gallery_collection(
            gallery,
            "2023-07-14 - Old Trip",
            members=CollectionMembers.SMART,
            lifecycle=CollectionLifecycle.IMPLICIT,
            strategy=CollectionStrategy.ALBUM_SERIES,
            albums=["nonexistent-id"],
        )
        # A third day renames and updates the Trip collection; a 2026 series
        # needs a new year directory, which the locked collections/ refuses.
        make_gallery_album(gallery, "2024-07-16 - 01 - Trip - Day 16")
        make_gallery_album(gallery, "2026-01-01 - 01 - Hike - Day 1")
        collections_dir = gallery / COLLECTIONS_DIR
        collections_dir.chmod(0o500)
        try:
            result = refresh_collections(gallery)
        finally:
            collections_dir.chmod(0o700)

        new_name = "2024-07-14--2024-07-16 - Trip"
        assert result.deleted == ("2023-07-14 - Old Trip",)
        assert result.renamed == ((old_dir.name, new_name),)
        assert result.updated == (new_name,)
        assert result.created == ()
        assert [error.kind for error in result.errors] == [
            CollectionRefreshErrorKind.FILESYSTEM_ERROR,
        ]
        assert not orphan_dir.exists()
        assert len(_load_metadata(old_dir.with_name(new_name)).albums) == 3

    @_ROOT_WRITES_ANYWHERE
    def test_failed_smart_collection_save_is_an_error(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir = gallery / COLLECTIONS_DIR / "2024" / "2024-07 - July"
        col_dir.mkdir(parents=True)
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.EXPLICIT,
                strategy=CollectionStrategy.DATE_RANGE,
            ),
        )
        metadata_dir = col_dir / ".photree"
        metadata_files = [metadata_dir, *metadata_dir.iterdir()]
        for path in metadata_files:
            path.chmod(0o500)
        try:
            result = refresh_collections(gallery)
        finally:
            for path in metadata_files:
                path.chmod(0o700)

        assert result.updated == ()
        assert [error.kind for error in result.errors] == [
            CollectionRefreshErrorKind.FILESYSTEM_ERROR,
        ]
