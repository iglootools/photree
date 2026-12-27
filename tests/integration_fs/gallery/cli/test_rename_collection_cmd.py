"""``gallery rename-collection``: a collection's title, and its albums' series."""

from pathlib import Path

import pytest

from photree.collection.refresh import refresh_collections
from tests.fakes import invoke_cli
from tests.testkit import (
    make_collection,
    make_era,
    make_event,
    make_gallery,
    make_gallery_album,
    make_theme,
    tree_snapshot,
)

_EVENTS = "collections/events/2024"


def _rename(collection: Path, title: str, *flags: str) -> list[str]:
    return ["gallery", "rename-collection", "-c", str(collection), title, *flags]


def _names(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    """Return an empty gallery."""
    return make_gallery(tmp_path, faces_enabled=False)


@pytest.fixture
def trip(gallery: Path) -> Path:
    """Return an event of three albums, one of them in a nested event."""
    _, first = make_gallery_album(gallery, "2024-07-01 - Rockies - Lake @ Banff")
    _, second = make_gallery_album(gallery, "2024-07-02 - Rockies - Hike [private]")
    _, third = make_gallery_album(gallery, "2024-07-03 - Canoeing - River")
    make_gallery_album(gallery, "2024-07-04 - Canoeing - Falls")
    _, nested = make_event(gallery, "2024-07-03 - Canoeing", albums=[third])
    event, _ = make_event(
        gallery,
        "2024-07-01--2024-07-03 - Rockies @ Alberta",
        albums=[first, second],
        collections=[nested],
    )
    return event


class TestRenameCollection:
    def test_keeps_the_date_and_location(self, gallery: Path, trip: Path) -> None:
        result = invoke_cli(_rename(trip, "Mountains"))

        assert result.exit_code == 0, result.output
        assert _names(gallery / _EVENTS) == [
            "2024-07-01--2024-07-03 - Mountains @ Alberta",
            "2024-07-03 - Canoeing",
            "2024-07-04 - Canoeing, Falls",
        ]

    def test_event_kept_for_an_album_keeps_the_new_title(self, gallery: Path) -> None:
        make_gallery_album(gallery, "2024-07-14 - Lake")
        assert refresh_collections(gallery).success

        result = invoke_cli(_rename(gallery / _EVENTS / "2024-07-14 - Lake", "Pond"))

        assert result.exit_code == 0, result.output
        assert _names(gallery / _EVENTS) == ["2024-07-14 - Pond"]

    def test_keeps_the_open_end_of_an_era(self, gallery: Path) -> None:
        era = make_era(gallery, "Lisbon", periods=["2024-07--"])

        result = invoke_cli(_rename(era, "Living in Lisbon"))

        assert result.exit_code == 0, result.output
        assert _names(era.parent) == ["2024-- - Living in Lisbon"]

    def test_leaves_the_albums_and_says_so(self, gallery: Path, trip: Path) -> None:
        before = _names(gallery / "albums/2024")

        result = invoke_cli(_rename(trip, "Mountains"))

        assert "2 album(s) keep the old title as their series" in result.output
        assert _names(gallery / "albums/2024") == before

    def test_renames_the_albums_named_after_it(
        self,
        gallery: Path,
        trip: Path,
    ) -> None:
        result = invoke_cli(_rename(trip, "Mountains", "--rename-albums"))

        assert result.exit_code == 0, result.output
        assert _names(gallery / "albums/2024") == [
            "2024-07-01 - Mountains - Lake @ Banff",
            "2024-07-02 - Mountains - Hike [private]",
            "2024-07-03 - Canoeing - River",
            "2024-07-04 - Canoeing - Falls",
        ]

    def test_renames_the_albums_of_nested_events(self, gallery: Path) -> None:
        _, lake = make_gallery_album(gallery, "2024-07-01 - Rockies - Lake")
        _, peak = make_gallery_album(gallery, "2024-07-02 - Rockies - Peak")
        _, nested = make_event(gallery, "2024-07-01 - Weekend", albums=[lake, peak])
        event, _ = make_event(gallery, "2024-07-01 - Rockies", collections=[nested])

        result = invoke_cli(_rename(event, "Mountains", "--rename-albums"))

        assert result.exit_code == 0, result.output
        assert _names(gallery / "albums/2024") == [
            "2024-07-01 - Mountains - Lake",
            "2024-07-02 - Mountains - Peak",
        ]

    def test_leaves_an_album_of_that_series_in_no_event(
        self,
        gallery: Path,
        trip: Path,
    ) -> None:
        make_gallery_album(gallery, "2024-12-01 - Rockies - Snow")
        make_gallery_album(gallery, "2024-12-02 - Rockies - Ice")

        result = invoke_cli(_rename(trip, "Mountains", "--rename-albums"))

        assert result.exit_code == 0, result.output
        assert "2024-12-01 - Rockies - Snow" in _names(gallery / "albums/2024")

    def test_dry_run_renames_nothing(self, gallery: Path, trip: Path) -> None:
        before = tree_snapshot(gallery)

        result = invoke_cli(_rename(trip, "Mountains", "--rename-albums", "-n"))

        assert result.exit_code == 0, result.output
        assert "3 name(s) would change." in result.output
        assert tree_snapshot(gallery) == before

    def test_same_title_changes_nothing(self, gallery: Path, trip: Path) -> None:
        before = tree_snapshot(gallery)

        result = invoke_cli(_rename(trip, "Rockies"))

        assert result.exit_code == 0, result.output
        assert "Nothing to rename." in result.output
        assert tree_snapshot(gallery) == before

    @pytest.mark.parametrize(
        ("title", "said"),
        [
            ("Lake @ Banff", "would not be read back as a title"),
            ("2023 - Rockies", "would not be read back as a title"),
            ("Rockies [private]", "would not be read back as a title"),
            ("Lake@Banff", "naming convention"),
            ("Lake - Hike", "naming convention"),
            (" ", "naming convention"),
        ],
    )
    def test_refuses_what_is_not_a_title(
        self,
        gallery: Path,
        trip: Path,
        title: str,
        said: str,
    ) -> None:
        before = tree_snapshot(gallery)

        result = invoke_cli(_rename(trip, title))

        assert result.exit_code == 1, result.output
        assert said in " ".join(result.output.split())
        assert tree_snapshot(gallery) == before

    def test_refuses_a_name_already_taken(self, gallery: Path) -> None:
        event, _ = make_event(gallery, "2024-07-01 - Rockies")
        make_event(gallery, "2024-07-01 - Mountains")

        result = invoke_cli(_rename(event, "Mountains"))

        assert result.exit_code == 1, result.output
        assert "Nothing was renamed." in result.output
        assert event.is_dir()

    def test_albums_are_renamed_for_an_event_only(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Canoe camping")

        result = invoke_cli(_rename(theme, "Canoeing", "--rename-albums"))

        assert result.exit_code == 1, result.output
        assert "--rename-albums is for events" in result.output
        assert theme.is_dir()

    def test_refuses_a_directory_that_is_no_collection(self, gallery: Path) -> None:
        directory = gallery / _EVENTS / "Rockies"
        directory.mkdir(parents=True)

        result = invoke_cli(_rename(directory, "Mountains"))

        assert result.exit_code == 1, result.output
        assert "is not a collection" in result.output

    def test_refuses_a_collection_outside_a_gallery(self, tmp_path: Path) -> None:
        event, _ = make_collection(tmp_path / "collections/events", "Rockies")

        result = invoke_cli(_rename(event, "Mountains"))

        assert result.exit_code == 1, result.output
        assert "is not in a gallery's collections/" in " ".join(result.output.split())
