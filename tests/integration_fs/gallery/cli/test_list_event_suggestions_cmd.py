"""``gallery list-event-suggestions``: what falls within the dates of an event."""

import csv
from io import StringIO
from pathlib import Path

import pytest

from photree.album.id import format_album_external_id
from photree.collection.id import format_collection_external_id
from photree.collection.refresh import refresh_collections
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from tests.fakes import invoke_cli
from tests.testkit import make_era, make_event, make_gallery, make_gallery_album

_YEAR = "collections/events/2024"


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    """Return a gallery with an event from July 1 to 10, of its two end days."""
    gallery = make_gallery(tmp_path, faces_enabled=False)
    ids = [
        make_gallery_album(gallery, name)[1]
        for name in ("2024-07-01 - Drive", "2024-07-10 - Lake")
    ]
    make_event(gallery, "2024-07-01--2024-07-10 - Rockies", albums=ids)
    return gallery


def _list(gallery: Path, *flags: str) -> str:
    result = invoke_cli(
        ["gallery", "list-event-suggestions", "-g", str(gallery), *flags],
    )
    assert result.exit_code == 0, result.output
    return result.output


def _suggested(gallery: Path) -> dict[str, str]:
    """Return the name of the event each album or event is suggested for."""
    return {
        Path(row["path"]).name: Path(row["event_path"]).name
        for row in csv.DictReader(StringIO(_list(gallery, "--output", "csv")))
    }


class TestListEventSuggestions:
    def test_lists_an_album_in_no_event_under_the_event(self, gallery: Path) -> None:
        _, album_id = make_gallery_album(gallery, "2024-07-05 - Dinner")
        event = load_collection_metadata(
            gallery / _YEAR / "2024-07-01--2024-07-10 - Rockies",
        )
        assert event is not None

        output = _list(gallery)

        assert (
            f"{format_collection_external_id(event.id)}  "
            f"{_YEAR}/2024-07-01--2024-07-10 - Rockies\n"
            f"  {format_album_external_id(album_id)}  2024-07-05 - Dinner\n"
        ) in output
        assert "1 suggestion(s)" in output

    @pytest.mark.parametrize(
        "name",
        ["2024-06-30 - Dinner", "2024-07-10--2024-07-11 - Dinner", "2024-07 - Month"],
    )
    def test_leaves_out_an_album_not_whole_within_it(
        self,
        gallery: Path,
        name: str,
    ) -> None:
        make_gallery_album(gallery, name)

        assert _list(gallery) == "No event suggestions.\n"

    def test_suggests_the_nested_event_rather_than_the_one_around(
        self,
        gallery: Path,
    ) -> None:
        make_event(gallery, "2024-07-04--2024-07-06 - Canoeing")
        make_gallery_album(gallery, "2024-07-05 - Dinner")

        assert _suggested(gallery) == {
            "2024-07-05 - Dinner": "2024-07-04--2024-07-06 - Canoeing",
            "2024-07-04--2024-07-06 - Canoeing": "2024-07-01--2024-07-10 - Rockies",
        }

    def test_leaves_out_a_nested_event(self, gallery: Path) -> None:
        _, nested = make_event(gallery, "2024-07-04--2024-07-06 - Canoeing")
        make_event(gallery, "2024-07-03--2024-07-07 - Lakes", collections=[nested])

        assert "2024-07-04--2024-07-06 - Canoeing" not in _suggested(gallery)

    def test_events_of_the_same_dates_are_not_suggested_for_each_other(
        self,
        gallery: Path,
    ) -> None:
        make_event(gallery, "2024-08-04 - Birthday")
        make_event(gallery, "2024-08-04 - Sunrise hike")

        assert _suggested(gallery) == {}

    def test_event_dated_by_a_month_holds_nothing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path / "other", faces_enabled=False)
        make_event(gallery, "2024-07 - Skating")
        make_gallery_album(gallery, "2024-07-05 - Dinner")

        assert _list(gallery) == "No event suggestions.\n"

    def test_suggests_an_album_and_not_the_event_kept_for_it(
        self,
        gallery: Path,
    ) -> None:
        make_gallery_album(gallery, "2024-07-05 - Dinner")
        make_gallery_album(gallery, "2024-07-04--2024-07-06 - Camping")
        assert refresh_collections(gallery).success

        assert _suggested(gallery) == {
            "2024-07-04--2024-07-06 - Camping": "2024-07-01--2024-07-10 - Rockies",
            "2024-07-05 - Dinner": "2024-07-01--2024-07-10 - Rockies",
        }

    def test_leaves_out_an_album_whose_own_event_is_nested(self, gallery: Path) -> None:
        make_gallery_album(gallery, "2024-07-05 - Dinner")
        assert refresh_collections(gallery).success
        dinner = load_collection_metadata(gallery / _YEAR / "2024-07-05 - Dinner")
        trip_dir = gallery / _YEAR / "2024-07-01--2024-07-10 - Rockies"
        trip = load_collection_metadata(trip_dir)
        assert dinner is not None
        assert trip is not None
        save_collection_metadata(
            trip_dir,
            trip.model_copy(update={"collections": [dinner.id]}),
        )

        assert _suggested(gallery) == {}

    def test_an_era_is_not_suggested(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path / "other", faces_enabled=False)
        make_era(gallery, "Living in Lisbon", periods=["2024"])
        make_gallery_album(gallery, "2024-07-05 - Dinner")

        assert _list(gallery) == "No event suggestions.\n"

    def test_csv_names_the_album_and_the_event(self, gallery: Path) -> None:
        _, album_id = make_gallery_album(gallery, "2024-07-05 - Dinner")

        [row] = csv.DictReader(StringIO(_list(gallery, "--output", "csv")))

        assert row["id"] == format_album_external_id(album_id)
        assert row["path"] == "albums/2024/2024-07-05 - Dinner"
        assert row["event_path"] == f"{_YEAR}/2024-07-01--2024-07-10 - Rockies"
        assert row["event_id"].startswith("collection_")
