from pathlib import Path

import pytest

from photree.album.naming import parse_album_name
from photree.collection.events.joining import (
    EventToJoin,
    ExistingEvent,
    plan_series_events,
)
from photree.foundation.ids import AlbumId, CollectionId

_GALLERY = Path("/gallery")
_EVENTS = _GALLERY / "collections" / "events"


def _plan(
    albums: list[str],
    *events: str,
    held: dict[str, list[str]] | None = None,
    others: tuple[str, ...] = (),
) -> dict[str, tuple[str, bool]]:
    """
    Return the name of the event each of *albums* goes into, and if it is new.

    *held* are the albums of events of the gallery, *others* are in none.
    """
    by_event = {**{name: [] for name in events}, **(held or {})}
    in_gallery = [*others, *(a for names in by_event.values() for a in names)]
    planned = plan_series_events(
        _GALLERY,
        {
            Path(name): parsed
            for name in albums
            for parsed in [parse_album_name(name)]
            if parsed is not None
        },
        [
            ExistingEvent(
                _EVENTS / "2024" / name,
                CollectionId(name),
                tuple(map(AlbumId, names)),
            )
            for name, names in by_event.items()
        ],
        {AlbumId(name): name for name in in_gallery},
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
                for name in (last, "2025-01-05 - Picnic", first)
                for parsed in [parse_album_name(name)]
                if parsed is not None
            },
            [],
            {},
        )

        event = EventToJoin(
            _EVENTS / "2024" / "2024-12-30--2025-01-04 - Trip to Lisbon",
            is_new=True,
        )
        assert planned == {Path(first): event, Path(last): event}

    def test_joins_the_event_of_the_album_before_it(self) -> None:
        # The event's accent is composed, the album's is not.
        event = "2024-07-14 - Café tour @ Lisbon"
        album = "2024-07-28 - Cafe\u0301 tour - Last one"

        # Its album does not say the series anymore.
        assert _plan([album], held={event: ["2024-07-14 - First one"]}) == {
            album: (event, False),
        }

    @pytest.mark.parametrize(
        ("between", "joins"),
        [
            ("2024-07-15 - Picnic", False),
            ("2024-07-15 - Picnic [private]", False),
            ("2024-07-15 - Picnic - Lunch", False),
            ("2024-07-15--2024-07-16 - Hostel", True),
            ("2024-07-15 - Hiking - Hills", True),
            ("2024-07-13 - Picnic", True),
            ("2024-07-17 - Picnic", True),
        ],
        ids=[
            "another",
            "private",
            "another-series",
            "several-days",
            "same-series",
            "before",
            "after",
        ],
    )
    def test_another_album_between_ends_the_series(
        self,
        between: str,
        *,
        joins: bool,
    ) -> None:
        event = "2024-07-14 - Hiking"
        album = "2024-07-16 - Hiking - Lake"

        planned = _plan(
            [album],
            held={event: ["2024-07-14 - Hiking - Peak"]},
            others=(between,),
        )

        expected = (event, False) if joins else ("2024-07-16 - Hiking", True)
        assert planned == {album: expected}

    def test_an_imported_album_between_ends_it_too(self) -> None:
        albums = ["2023-12-25 - Christmas - Tree", "2024-12-25 - Christmas - Dinner"]

        assert _plan([*albums, "2024-07-14 - Picnic"]) == {
            albums[0]: ("2023-12-25 - Christmas", True),
            albums[1]: ("2024-12-25 - Christmas", True),
        }

    def test_joins_the_nearest_of_two_events(self) -> None:
        album = "2024-07-10 - Hiking - Lake"
        held = {
            "2024-07-05 - Hiking": ["2024-07-05 - Hiking - Peak"],
            "2024-07-12 - Hiking": ["2024-07-12 - Hiking - Hills"],
        }

        assert _plan([album], held=held) == {album: ("2024-07-12 - Hiking", False)}

    def test_joins_an_event_through_the_one_nested_in_it(self) -> None:
        album = "2024-07-16 - Iceland - Lake"
        outer, inner = CollectionId("outer"), CollectionId("inner")
        drive = AlbumId("drive")

        planned = plan_series_events(
            _GALLERY,
            {
                Path(album): parsed
                for parsed in [parse_album_name(album)]
                if parsed is not None
            },
            [
                ExistingEvent(
                    _EVENTS / "2024" / "2024-07-14 - Iceland",
                    outer,
                    collections=(inner,),
                ),
                ExistingEvent(_EVENTS / "2024" / "2024-07-14 - Days", inner, (drive,)),
            ],
            {drive: "2024-07-14 - Drive"},
        )

        assert planned == {
            Path(album): EventToJoin(
                _EVENTS / "2024" / "2024-07-14 - Iceland",
                is_new=False,
            ),
        }

    @pytest.mark.parametrize(
        ("event", "joins"),
        [
            ("Hiking", True),
            ("2024-07-10--2024-07-20 - Hiking", True),
            ("2024-07-10 - Hiking", False),
        ],
        ids=["no-date", "on-those-days", "other-days"],
    )
    def test_joins_an_event_made_before_its_albums(
        self,
        event: str,
        *,
        joins: bool,
    ) -> None:
        album = "2024-07-14 - Hiking - Lake"

        expected = (event, False) if joins else ("2024-07-14 - Hiking", True)
        assert _plan([album], event) == {album: expected}
