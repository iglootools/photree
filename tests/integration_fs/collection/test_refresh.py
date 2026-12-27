import os
import unicodedata
from pathlib import Path

import pytest

from photree.album.store.curated import AlbumKind, activities_path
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
    CATEGORY_DIRS,
    CollectionMetadata,
    ThemeCategory,
    ThemeMatches,
    Thread,
)
from photree.foundation.layout import COLLECTIONS_DIR, EVENTS_DIR, THEMES_DIR
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.store.metadata import save_gps_track_metadata
from tests.testkit import (
    make_collection,
    make_era,
    make_event,
    make_gallery,
    make_gallery_album,
    make_gps_track,
    make_selection,
    make_theme,
    tree_snapshot,
    write_file,
)

_ALL_CATEGORIES = tuple(CATEGORY_DIRS.values())
"""What the first refresh of a gallery creates, whatever it holds."""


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


def _events_dir(gallery: Path) -> Path:
    return gallery / COLLECTIONS_DIR / EVENTS_DIR


def _names(gallery: Path) -> list[str]:
    """Return the collections of *gallery*, relative to ``collections/``."""
    root = gallery / COLLECTIONS_DIR
    return sorted(str(d.relative_to(root)) for d in discover_collections(root))


class TestEventNames:
    def test_event_takes_the_dates_of_its_albums(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, first = make_gallery_album(gallery, "2024-07-14 - Hiking")
        _, last = make_gallery_album(gallery, "2024-07-16 - Kayaking")
        event, event_id = make_event(gallery, "2024 - Iceland", albums=[last, first])

        result = refresh_collections(gallery)

        new_name = "2024-07-14--2024-07-16 - Iceland"
        assert result == CollectionRefreshResult(
            renamed=(("2024 - Iceland", new_name),),
            created=_ALL_CATEGORIES,
        )
        assert _names(gallery) == [f"events/2024/{new_name}"]
        assert _load_metadata(event.with_name(new_name)).id == event_id

    def test_event_takes_the_dates_of_its_nested_events(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, hike = make_gallery_album(gallery, "2024-07-14 - Hiking")
        _, sail = make_gallery_album(gallery, "2025-01-02 - Sailing")
        _, nested = make_event(gallery, "Sailing trip", albums=[sail])
        make_event(gallery, "Year off", albums=[hike], collections=[nested])

        assert refresh_collections(gallery).success

        assert _names(gallery) == [
            "events/2024/2024-07-14--2025-01-02 - Year off",
            "events/2025/2025-01-02 - Sailing trip",
        ]

    def test_event_without_albums_keeps_its_name(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_event(gallery, "2024 - Planned")
        make_event(gallery, "Someday")

        assert refresh_collections(gallery) == CollectionRefreshResult(
            created=_ALL_CATEGORIES,
        )
        assert _names(gallery) == ["events/2024/2024 - Planned", "events/Someday"]

    def test_event_keeps_its_private_tag_and_location(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - Hiking")
        make_event(gallery, "2024 - Trip @ Iceland [private]", albums=[album])

        assert refresh_collections(gallery).success
        assert _names(gallery) == [
            "events/2024/2024-07-14 - Trip @ Iceland [private]",
        ]

    def test_misplaced_event_moves_under_its_year(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_collection(_events_dir(gallery) / "2019", "2024-07 - Iceland")

        assert refresh_collections(gallery).success
        assert _names(gallery) == ["events/2024/2024-07 - Iceland"]

    def test_case_only_difference_is_no_conflict(self, tmp_path: Path) -> None:
        """Regression: an event moved to another year found itself in its way."""
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - Hiking")
        make_event(gallery, "2024 - trip", albums=[album])
        make_event(gallery, "2024 - Trip B")

        assert refresh_collections(gallery).success
        assert _names(gallery) == [
            "events/2024/2024 - Trip B",
            "events/2024/2024-07-14 - trip",
        ]

    def test_events_can_swap_names(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, one = make_gallery_album(gallery, "2024-07-14 - One")
        _, two = make_gallery_album(gallery, "2024-07-15 - Two")
        _, first = make_event(gallery, "2024-07-15 - Trip", albums=[one])
        _, second = make_event(gallery, "2024-07-14 - Trip", albums=[two])

        assert refresh_collections(gallery).success

        year = _events_dir(gallery) / "2024"
        assert _load_metadata(year / "2024-07-14 - Trip").id == first
        assert _load_metadata(year / "2024-07-15 - Trip").id == second

    def test_selections_are_left_alone(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        selection, _ = make_selection(gallery, "2019 - Best", images=["x"])
        before = tree_snapshot(selection)

        assert refresh_collections(gallery) == CollectionRefreshResult(
            created=_ALL_CATEGORIES,
        )
        assert tree_snapshot(selection) == before

    def test_album_names_are_left_alone(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, album_id = make_gallery_album(gallery, "2024-07-14 - Trip - Hiking")
        make_gallery_album(gallery, "2024-07-15 - Trip - Kayaking")
        make_event(gallery, "2024-07-14 - Trip", albums=[album_id])

        assert refresh_collections(gallery) == CollectionRefreshResult(
            created=_ALL_CATEGORIES,
            created_events=("2024-07-15 - Trip, Kayaking",),
        )
        assert album.is_dir()
        assert _names(gallery) == [
            "events/2024/2024-07-14 - Trip",
            "events/2024/2024-07-15 - Trip, Kayaking",
        ]

    def test_second_refresh_changes_nothing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(
            gallery,
            f"2024-07-14 - {unicodedata.normalize('NFD', 'Camaná')}",
        )
        make_event(
            gallery,
            f"2024 - {unicodedata.normalize('NFC', 'Camaná')}",
            albums=[album],
        )
        assert refresh_collections(gallery).renamed

        assert refresh_collections(gallery) == CollectionRefreshResult()


class TestEras:
    def test_era_lists_the_albums_and_events_of_its_periods(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, in_event = make_gallery_album(gallery, "2024-07-14 - Hiking")
        alone, later = (
            make_gallery_album(gallery, name, kind=AlbumKind.MISCELLANEOUS)[1]
            for name in ("2024-07-20 - Bits", "2025-06-01 - More bits")
        )
        make_gallery_album(
            gallery,
            "2024-10-01 - Autumn",
            kind=AlbumKind.MISCELLANEOUS,
        )
        # The event has no date of its own until this very refresh.
        _, trip = make_event(gallery, "Trip", albums=[in_event])
        era = make_era(
            gallery,
            "Living in Lisbon",
            periods=["2024-07--2024-09", "2025-05--"],
        )
        selection, _ = make_selection(gallery, "Best")
        before = _load_metadata(selection)

        result = refresh_collections(gallery)

        assert result == CollectionRefreshResult(
            renamed=(("Trip", "2024-07-14 - Trip"),),
            updated=("2024-- - Living in Lisbon",),
            created=_ALL_CATEGORIES,
        )
        filled = _load_metadata(era)
        assert filled.albums == [alone, later]
        assert filled.collections == [trip]
        assert filled.thread == "place"
        assert _load_metadata(selection) == before
        assert refresh_collections(gallery) == CollectionRefreshResult()

    def test_one_album_can_be_in_eras_that_overlap(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - Hiking")
        _, trip = make_event(gallery, "2024-07-14 - Trip", albums=[album])
        eras = [
            make_era(gallery, "Lisbon", thread=Thread.PLACE, periods=["2024"]),
            make_era(
                gallery,
                "University",
                thread=Thread.OCCUPATION,
                periods=["2023--2024"],
            ),
        ]

        assert refresh_collections(gallery).success
        assert [_load_metadata(era).collections for era in eras] == [[trip], [trip]]

    def test_what_left_the_periods_leaves_the_era(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Hiking")
        era = make_era(gallery, "Lisbon", periods=["2024"])
        refresh_collections(gallery)

        album.rename(album.with_name("2025-07-14 - Hiking"))

        assert refresh_collections(gallery).updated == ("2024 - Lisbon",)
        assert _load_metadata(era).albums == []

    def test_era_is_named_after_its_periods(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        era = make_era(gallery, "Lisbon", periods=["2009-09--2012-06", "2024--"])
        undated = era.rename(era.with_name("Lisbon"))
        _, album = make_gallery_album(gallery, "2010-07-14 - Hiking")
        _, trip = make_event(gallery, "2010-07-14 - Trip", albums=[album])

        dry = _dry_run(gallery)

        assert dry.renamed == (("Lisbon", "2009-- - Lisbon"),)
        assert refresh_collections(gallery) == dry
        assert not undated.exists()
        assert _load_metadata(era).collections == [trip]
        assert refresh_collections(gallery) == CollectionRefreshResult()

    @pytest.mark.skipif(
        os.geteuid() == 0,
        reason="root writes whatever the permissions",
    )
    def test_failed_write_reports_the_changes_made_before_it(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - Hiking")
        make_event(gallery, "Trip", albums=[album])
        make_era(gallery, "A", periods=["2024"])
        stuck = make_era(gallery, "B", periods=["2024"])
        metadata_dir = stuck / ".photree"
        metadata_dir.chmod(0o500)
        try:
            result = refresh_collections(gallery)
        finally:
            metadata_dir.chmod(0o700)

        assert result.renamed == (("Trip", "2024-07-14 - Trip"),)
        assert result.updated == ("2024 - A",)
        assert [(e.kind, e.path) for e in result.errors] == [
            (CollectionRefreshErrorKind.MEMBERS_NOT_WRITTEN, stuck),
        ]


class TestThemes:
    def test_creates_the_directories_of_the_categories(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_theme(gallery, "Family", category=ThemeCategory.PEOPLE)
        themes_dir = gallery / COLLECTIONS_DIR / THEMES_DIR

        result = refresh_collections(gallery)

        assert {d.name for d in themes_dir.iterdir()} == set(_ALL_CATEGORIES)
        assert set(result.created) == set(_ALL_CATEGORIES) - {"People"}
        assert refresh_collections(gallery).created == ()

    def test_stops_on_a_theme_in_no_category(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        theme = make_theme(gallery, "Rides")
        misplaced = theme.rename(theme.parent.parent / "Rides")

        assert refresh_collections(gallery).errors == (
            CollectionRefreshError(
                CollectionRefreshErrorKind.THEME_WITHOUT_CATEGORY,
                path=misplaced,
            ),
        )

    def test_fills_a_theme_and_leaves_what_was_added_by_hand(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, ride = make_gallery_album(
            gallery,
            "2024-07-14 - Night ride",
            activities=["cycling"],
        )
        _, added = make_gallery_album(gallery, "2024-07-16 - Repairs")
        rides = make_theme(gallery, "Rides", activities=["cycling"])
        save_collection_metadata(
            rides,
            _load_metadata(rides).model_copy(update={"albums": [added]}),
        )

        result = refresh_collections(gallery)

        assert result.updated == ("Rides",)
        assert _load_metadata(rides).albums == [added]
        assert _load_metadata(rides).matched == ThemeMatches(albums=[ride])
        assert refresh_collections(gallery).updated == ()

    @pytest.mark.parametrize(
        ("corrected", "is_matched"),
        [(None, True), (("walk",), False)],
        ids=["as-recorded", "corrected"],
    )
    @pytest.mark.parametrize("links_recording", [False, True])
    def test_matches_an_album_by_the_track_it_links_to(
        self,
        tmp_path: Path,
        *,
        corrected: tuple[str, ...] | None,
        is_matched: bool,
        links_recording: bool,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album_dir, album = make_gallery_album(gallery, "2024-07-14 - Lake")
        track_dir, track = make_gps_track(gallery, files=["lake.fit"])
        save_gps_track_metadata(
            track_dir,
            track.model_copy(update={"activities": corrected}),
        )
        link = (
            format_gps_recording_external_id(next(iter(track.recordings)))
            if links_recording
            else format_gps_track_external_id(track.id)
        )
        write_file(activities_path(album_dir), f"recorded:\n- gps-track: {link}\n")
        hikes = make_theme(gallery, "Hikes", activities=["hiking"])

        refresh_collections(gallery)

        matches = ThemeMatches(albums=[album] if is_matched else [])
        assert _load_metadata(hikes).matched == matches


class TestDryRun:
    def test_reports_what_the_refresh_does_and_writes_nothing(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - Hiking")
        make_event(gallery, "Iceland", albums=[album])
        make_era(gallery, "Lisbon", periods=["2024"])
        before = tree_snapshot(gallery)

        dry = _dry_run(gallery)

        assert tree_snapshot(gallery) == before
        assert dry.renamed == (("Iceland", "2024-07-14 - Iceland"),)
        assert dry.updated == ("2024 - Lisbon",)
        assert refresh_collections(gallery) == dry


class TestRefusals:
    def _refused(self, gallery: Path) -> tuple[CollectionRefreshError, ...]:
        """Return the errors of a refresh, which must have written nothing."""
        before = tree_snapshot(gallery)
        result = refresh_collections(gallery)
        assert result.renamed == ()
        assert tree_snapshot(gallery) == before
        return result.errors

    def test_invalid_collection_name(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        event, _ = make_event(gallery, "2024-13 - Foo")

        assert [(e.kind, e.path) for e in self._refused(gallery)] == [
            (CollectionRefreshErrorKind.COLLECTION_NAMING, event),
        ]

    def test_invalid_album_name(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 -  Double Space")

        [error] = self._refused(gallery)
        assert (error.kind, error.path) == (
            CollectionRefreshErrorKind.ALBUM_NAMING,
            album,
        )
        assert error.naming_issues

    def test_collection_in_no_kinds_directory(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        old, _ = make_collection(gallery / COLLECTIONS_DIR / "2024", "2024 - Trip")

        assert self._refused(gallery) == (
            CollectionRefreshError(
                CollectionRefreshErrorKind.COLLECTION_WITHOUT_KIND,
                path=old,
            ),
        )

    def test_album_and_event_in_two_events(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, album_id = make_gallery_album(gallery, "2024-07-14 - Hiking")
        nested, nested_id = make_event(gallery, "2024 - Nested")
        first, _ = make_event(
            gallery,
            "2024 - A",
            albums=[album_id],
            collections=[nested_id],
        )
        second, _ = make_event(
            gallery,
            "2024 - B",
            albums=[album_id],
            collections=[nested_id],
        )

        assert self._refused(gallery) == tuple(
            CollectionRefreshError(
                CollectionRefreshErrorKind.IN_SEVERAL_EVENTS,
                path=path,
                events=(first, second),
            )
            for path in (album, nested)
        )

    def test_events_containing_each_other(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        first, first_id = make_event(gallery, "2024 - A")
        second, second_id = make_event(gallery, "2024 - B", collections=[first_id])
        save_collection_metadata(
            first,
            CollectionMetadata(id=first_id, collections=[second_id]),
        )

        assert self._refused(gallery) == tuple(
            CollectionRefreshError(CollectionRefreshErrorKind.EVENT_CYCLE, path=path)
            for path in (first, second)
        )

    def test_era_without_settings(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        era, _ = make_collection(gallery / COLLECTIONS_DIR / "eras", "Lisbon")

        assert self._refused(gallery) == (
            CollectionRefreshError(CollectionRefreshErrorKind.INCOMPLETE_ERA, path=era),
        )

    def test_name_taken_by_a_directory(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - Hiking")
        event, _ = make_event(gallery, "2024 - Trip", albums=[album])
        taken = event.with_name("2024-07-14 - Trip")
        taken.mkdir()

        assert self._refused(gallery) == (
            CollectionRefreshError(
                CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS,
                path=event,
                target=taken,
            ),
        )

    def test_one_name_for_two_events(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, one = make_gallery_album(gallery, "2024-07-14 - 01 - One")
        _, two = make_gallery_album(gallery, "2024-07-14 - 02 - Two")
        first, _ = make_event(gallery, "2024 - Trip", albums=[one])
        second, _ = make_event(gallery, "2024-07 - Trip", albums=[two])

        assert [(e.kind, e.path) for e in self._refused(gallery)] == [
            (CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS, path)
            for path in (first, second)
        ]

    def test_name_too_long_once_dated(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, one = make_gallery_album(gallery, "2024-07-14 - One")
        _, two = make_gallery_album(gallery, "2024-07-16 - Two")
        event, _ = make_event(gallery, f"2024 - {'T' * 240}", albums=[one, two])

        assert self._refused(gallery) == (
            CollectionRefreshError(
                CollectionRefreshErrorKind.DATED_NAME_TOO_LONG,
                path=event,
            ),
        )

    def test_name_of_an_era_taken_by_a_directory(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        era = make_era(gallery, "Lisbon", periods=["2024"])
        undated = era.rename(era.with_name("Lisbon"))
        era.mkdir()

        assert [(e.kind, e.path, e.target) for e in self._refused(gallery)] == [
            (CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS, undated, era),
        ]

    def test_only_an_era_may_have_no_end(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - Hiking")
        event, _ = make_event(gallery, "Trip", albums=[album])
        open_ended = event.rename(event.with_name("2024-- - Trip"))

        assert [(e.kind, e.path) for e in self._refused(gallery)] == [
            (CollectionRefreshErrorKind.COLLECTION_NAMING, open_ended),
        ]


class TestMoveFailure:
    def _gallery(self, tmp_path: Path) -> tuple[Path, Path]:
        """Make a gallery whose event is to move to 2025, and return both."""
        gallery = make_gallery(tmp_path)
        _, one = make_gallery_album(gallery, "2024-07-14 - One")
        make_event(gallery, "2024 - Fine", albums=[one])
        _, two = make_gallery_album(gallery, "2025-07-14 - Two")
        event, _ = make_event(gallery, "2024 - Moving", albums=[two])
        return gallery, event

    def test_every_event_is_moved_back(self, tmp_path: Path) -> None:
        gallery, event = self._gallery(tmp_path)
        # A file where the 2025 year directory should go makes the move fail.
        write_file(_events_dir(gallery) / "2025")
        before = _names(gallery)

        result = refresh_collections(gallery)

        assert [(e.kind, e.path, e.stranded) for e in result.errors] == [
            (CollectionRefreshErrorKind.COLLECTION_MOVE_FAILED, event, ()),
        ]
        assert result.renamed == ()
        assert _names(gallery) == before

    @pytest.mark.skipif(
        os.geteuid() == 0,
        reason="root writes whatever the permissions",
    )
    def test_refused_write_is_an_error(self, tmp_path: Path) -> None:
        gallery, event = self._gallery(tmp_path)
        before = _names(gallery)
        event.parent.chmod(0o500)
        try:
            result = refresh_collections(gallery)
        finally:
            event.parent.chmod(0o700)

        [error] = result.errors
        assert error.kind is CollectionRefreshErrorKind.COLLECTION_MOVE_FAILED
        assert isinstance(error.cause, PermissionError)
        assert _names(gallery) == before

    def test_moves_leave_no_staging_directory_behind(self, tmp_path: Path) -> None:
        gallery, _ = self._gallery(tmp_path)

        assert refresh_collections(gallery).renamed
        assert not (gallery / ".photree" / "staging").exists()
