from pathlib import Path

import pytest

from photree.album.naming import parse_album_name
from photree.collection.event_joining import (
    EventToJoin,
    ExistingEvent,
    plan_series_events,
)
from photree.foundation.ids import CollectionId

_GALLERY = Path("/gallery")
_EVENTS = _GALLERY / "collections" / "events"


def _plan(albums: list[str], *events: str) -> dict[str, tuple[str, bool]]:
    """Return the name of the event each of *albums* goes into, and if it is new."""
    planned = plan_series_events(
        _GALLERY,
        {
            Path(name): parsed
            for name in albums
            for parsed in [parse_album_name(name)]
            if parsed is not None
        },
        [ExistingEvent(_EVENTS / "2024" / name, CollectionId(name)) for name in events],
    )
    return {key.name: (e.path.name, e.is_new) for key, e in planned.items()}


class TestPlanSeriesEvents:
    def test_albums_of_one_series_get_one_event_dated_after_them(self) -> None:
        first = "2024-12-30 - Trip to Lisbon - Old town"
        last = "2025-01-04 - Trip to Lisbon - Beach [private]"

        planned = plan_series_events(
            _GALLERY,
            {
                Path(name): parsed
                for name in (last, "2025-01-02 - Picnic", first)
                for parsed in [parse_album_name(name)]
                if parsed is not None
            },
            [],
        )

        event = EventToJoin(
            _EVENTS / "2024" / "2024-12-30--2025-01-04 - Trip to Lisbon",
            is_new=True,
        )
        assert planned == {Path(first): event, Path(last): event}

    def test_joins_the_event_of_that_title(self) -> None:
        event = "2024-07-14--2024-07-20 - Café tour @ Lisbon"
        # The event's accent is composed, the album's is not.
        album = "2024-07-22 - Cafe\u0301 tour - Last one"

        assert _plan([album], event) == {album: (event, False)}

    @pytest.mark.parametrize(
        ("day", "joins"),
        [("07", True), ("06", False), ("27", True), ("28", False)],
    )
    def test_joins_an_event_at_most_a_week_away(self, day: str, *, joins: bool) -> None:
        event = "2024-07-14--2024-07-20 - Hiking"
        album = f"2024-07-{day} - Hiking - Lake"

        expected = (event, False) if joins else (f"2024-07-{day} - Hiking", True)
        assert _plan([album], event) == {album: expected}

    def test_joins_the_nearest_of_two_events(self) -> None:
        album = "2024-07-10 - Hiking - Lake"

        assert _plan([album], "2024-07-05 - Hiking", "2024-07-12 - Hiking") == {
            album: ("2024-07-12 - Hiking", False),
        }

    def test_joins_an_event_without_a_date_when_no_other_fits(self) -> None:
        near, far = "2024-07-14 - Hiking - Lake", "2024-09-14 - Hiking - Hills"

        assert _plan([near, far], "Hiking", "2024-07-15 - Hiking") == {
            near: ("2024-07-15 - Hiking", False),
            far: ("Hiking", False),
        }

    def test_albums_far_apart_get_an_event_each(self) -> None:
        albums = ["2023-12-25 - Christmas - Tree", "2024-12-25 - Christmas - Dinner"]

        assert _plan(albums) == {
            albums[0]: ("2023-12-25 - Christmas", True),
            albums[1]: ("2024-12-25 - Christmas", True),
        }
