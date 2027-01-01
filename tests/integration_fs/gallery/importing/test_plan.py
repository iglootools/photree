from pathlib import Path

from photree.album.batch.index import AlbumIndex
from photree.album.id import generate_album_id
from photree.album.store.metadata import save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.collection.events.joining import ExistingEvent
from photree.collection.id import generate_collection_id
from photree.gallery.importing.plan import (
    ClobberConflict,
    GalleryDuplicate,
    ImportAction,
    plan_imports,
)
from tests.testkit import write_file


def _make_source(
    base: Path,
    name: str,
    *,
    album_id: str | None = None,
    media: bool = True,
) -> Path:
    d = base / name
    d.mkdir(parents=True, exist_ok=True)
    if media:
        write_file(d / "ios-main/orig-img/IMG_0001.HEIC")
    if album_id is not None:
        save_album_metadata(d, AlbumMetadata(id=album_id))
    return d


def _empty_index() -> AlbumIndex:
    return AlbumIndex(id_to_path={}, duplicates={})


class TestPlanImportsActions:
    def test_new_album(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        result = plan_imports([source], _empty_index(), gallery, reimport=False)

        assert not result.has_errors
        assert result.plans[0].action is ImportAction.NEW

    def test_skip_when_target_exists(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")
        target = gallery / "albums" / "2024" / "2024-07-14 - Hiking"
        _make_source(target.parent, target.name)

        result = plan_imports([source], _empty_index(), gallery, reimport=False)

        assert not result.has_errors
        assert result.plans[0].action is ImportAction.SKIP
        assert result.plans[0].existing == target

    def test_reimport_when_target_exists(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")
        (gallery / "albums" / "2024" / "2024-07-14 - Hiking").mkdir(parents=True)

        result = plan_imports([source], _empty_index(), gallery, reimport=True)

        assert not result.has_errors
        assert result.plans[0].action is ImportAction.REIMPORT

    def test_skip_when_id_in_gallery(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        album_id = generate_album_id()
        source = _make_source(
            tmp_path / "src",
            "2024-07-14 - Hiking",
            album_id=album_id,
        )
        existing = _make_source(gallery / "albums/2024", "2024-07-14 - Hiking")
        index = AlbumIndex(id_to_path={album_id: existing}, duplicates={})

        result = plan_imports([source], index, gallery, reimport=False)

        assert not result.has_errors
        plan = result.plans[0]
        assert plan.action is ImportAction.SKIP
        assert plan.existing == existing


class TestPlanImportsErrors:
    def test_naming_error(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        source = _make_source(tmp_path / "src", "no-date-here")

        result = plan_imports([source], _empty_index(), gallery, reimport=False)

        assert result.has_errors
        assert result.naming_errors

    def test_structure_error(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking", media=False)

        result = plan_imports([source], _empty_index(), gallery, reimport=False)

        assert result.has_errors
        assert source in result.structure_errors

    def test_clobber_conflict(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        source = _make_source(
            tmp_path / "src",
            "2024-07-14 - Hiking",
            album_id=generate_album_id(),
        )
        # A *different* album already occupies the target name.
        target = gallery / "albums" / "2024" / "2024-07-14 - Hiking"
        target.mkdir(parents=True)
        save_album_metadata(target, AlbumMetadata(id=generate_album_id()))

        result = plan_imports([source], _empty_index(), gallery, reimport=True)

        assert result.has_errors
        assert result.clobber_conflicts
        assert not result.to_import

    def test_target_taken_by_a_directory_without_album_yaml_is_a_conflict(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the source was skipped as already imported, or lost its ID."""
        gallery = tmp_path / "gallery"
        album_id = generate_album_id()
        source = _make_source(
            tmp_path / "src",
            "2024-07-14 - Hiking",
            album_id=album_id,
        )
        target = gallery / "albums" / "2024" / "2024-07-14 - Hiking"
        write_file(target / "notes.txt")

        result = plan_imports([source], _empty_index(), gallery, reimport=True)

        assert result.clobber_conflicts == (
            ClobberConflict(
                source=source,
                existing=target,
                source_id=album_id,
                existing_id=None,
            ),
        )
        assert not result.to_import

    def test_id_shared_by_several_gallery_albums_is_an_error(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the reimport targeted whichever album the index kept."""
        gallery = tmp_path / "gallery"
        album_id = generate_album_id()
        copies = (
            gallery / "albums" / "2024" / "2024-07-14 - Hiking",
            gallery / "albums" / "2024" / "2024-07-14 - Hiking copy",
        )
        index = AlbumIndex(
            id_to_path={album_id: copies[0]},
            duplicates={album_id: copies},
        )
        source = _make_source(
            tmp_path / "src",
            "2024-07-14 - Hiking",
            album_id=album_id,
        )

        result = plan_imports([source], index, gallery, reimport=True)

        assert result.gallery_duplicate_ids == (
            GalleryDuplicate(source=source, album_id=album_id, paths=copies),
        )
        assert result.has_errors

    def test_collision_within_batch(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        a = _make_source(tmp_path / "src", "2024-07-14 - Morning")
        b = _make_source(tmp_path / "src", "2024-07-14 - Evening")

        result = plan_imports([a, b], _empty_index(), gallery, reimport=False)

        assert result.has_errors
        assert result.date_collisions

    def test_collision_against_gallery(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        existing = gallery / "albums" / "2024" / "2024-07-14 - Existing"
        index = AlbumIndex(id_to_path={generate_album_id(): existing}, duplicates={})
        source = _make_source(tmp_path / "src", "2024-07-14 - New")

        result = plan_imports([source], index, gallery, reimport=False)

        assert result.has_errors
        assert result.date_collisions

    def test_series_of_one_new_album_is_a_warning(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        alone = gallery / "albums" / "2023" / "2023-07-14 - Hill - Ascent"
        index = AlbumIndex(id_to_path={generate_album_id(): alone}, duplicates={})
        source = _make_source(tmp_path / "src", "2024-07-14 - Peak - Ascent")

        result = plan_imports([source], index, gallery, reimport=False)

        assert not result.has_errors
        assert result.lone_series == ("2024-07-14 - Peak - Ascent",)

    def test_series_continued_in_the_gallery_is_fine(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        existing = gallery / "albums" / "2024" / "2024-07-14 - Peak - Ascent"
        index = AlbumIndex(id_to_path={generate_album_id(): existing}, duplicates={})
        source = _make_source(tmp_path / "src", "2024-07-15 - Peak - Descent")

        result = plan_imports([source], index, gallery, reimport=False)

        assert result.lone_series == ()

    def test_joining_an_event_is_not_alone(self, tmp_path: Path) -> None:
        # The album of the event does not say the series anymore.
        gallery = tmp_path / "gallery"
        first = generate_album_id()
        existing = gallery / "albums" / "2024" / "2024-07-14 - Ascent"
        source = _make_source(tmp_path / "src", "2024-07-15 - Peak - Descent")

        result = plan_imports(
            [source],
            AlbumIndex(id_to_path={first: existing}, duplicates={}),
            gallery,
            reimport=False,
            events=[
                ExistingEvent(
                    gallery / "collections/events/2024/2024-07-14 - Peak",
                    generate_collection_id(),
                    (first,),
                ),
            ],
        )

        assert result.lone_series == ()

    def test_no_collision_with_distinct_parts(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        a = _make_source(tmp_path / "src", "2024-07-14 - 01 - Morning")
        b = _make_source(tmp_path / "src", "2024-07-14 - 02 - Evening")

        result = plan_imports([a, b], _empty_index(), gallery, reimport=False)

        assert not result.has_errors
        assert all(p.action is ImportAction.NEW for p in result.plans)


class TestPlanImportsRenamedSource:
    def test_rename_onto_other_album_is_a_clobber_conflict(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the ID match short-circuited the clobber check."""
        gallery = tmp_path / "gallery"
        album_id = generate_album_id()
        existing = gallery / "albums" / "2024" / "2024-07-14 - Hiking"
        occupant_id = generate_album_id()
        occupied = gallery / "albums" / "2024" / "2024-07-14 - Hiking the Rockies"
        occupied.mkdir(parents=True)
        save_album_metadata(occupied, AlbumMetadata(id=occupant_id))
        source = _make_source(tmp_path / "src", occupied.name, album_id=album_id)
        index = AlbumIndex(
            id_to_path={album_id: existing, occupant_id: occupied},
            duplicates={},
        )

        result = plan_imports([source], index, gallery, reimport=True)

        assert result.clobber_conflicts == (
            ClobberConflict(
                source=source,
                existing=occupied,
                source_id=album_id,
                existing_id=occupant_id,
            ),
        )
        assert not result.to_import

    def test_rename_onto_free_name_is_a_reimport(self, tmp_path: Path) -> None:
        gallery = tmp_path / "gallery"
        album_id = generate_album_id()
        existing = gallery / "albums" / "2024" / "2024-07-14 - Hiking"
        source = _make_source(
            tmp_path / "src",
            "2024-07-14 - Hiking the Rockies",
            album_id=album_id,
        )
        index = AlbumIndex(id_to_path={album_id: existing}, duplicates={})

        result = plan_imports([source], index, gallery, reimport=True)

        assert not result.has_errors
        assert result.plans[0].action is ImportAction.REIMPORT
        assert result.plans[0].existing == existing
