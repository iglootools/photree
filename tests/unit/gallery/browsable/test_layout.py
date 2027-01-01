from pathlib import Path

import pytest

from photree.collection.store.protocol import (
    CollectionMetadata,
    EraPeriod,
    SelectionSubject,
    ThemeMatches,
    Thread,
)
from photree.foundation.ids import AlbumId, CollectionId
from photree.gallery.browsable.layout import (
    Contents,
    NamedCollection,
    event_length_dir,
    names_inside_event,
    plan_layout,
)

_A, _B, _C = map(AlbumId, "abc")
_LAKE = AlbumId("lake")
_HOME = AlbumId("home")
_PEAK = AlbumId("peak")
_TOWN = AlbumId("town")
_ALONE = AlbumId("alone")
_TRACKED = AlbumId("tracked")
_TRIP = CollectionId("trip")
_DAY = CollectionId("day")
_SECRET = CollectionId("secret")
_CLIMB = CollectionId("climb")
_BEST = CollectionId("best")
_TRIPS = CollectionId("trips")
_OSLO = CollectionId("Oslo")
_FIRST = CollectionId("first")
_SECOND = CollectionId("second")


def _event(
    name: str,
    *,
    albums: tuple[AlbumId, ...] = (),
    events: tuple[CollectionId, ...] = (),
    follows_album: bool | None = None,
) -> NamedCollection:
    return NamedCollection(
        name,
        CollectionMetadata(
            id=name,
            albums=list(albums),
            collections=list(events),
            follows_album=follows_album,
        ),
    )


def _era(
    name: str,
    periods: list[EraPeriod],
    *,
    albums: tuple[AlbumId, ...] = (),
    events: tuple[CollectionId, ...] = (),
) -> NamedCollection:
    return NamedCollection(
        name,
        CollectionMetadata(
            id=name,
            thread=Thread.HOME,
            periods=periods,
            albums=list(albums),
            collections=list(events),
        ),
    )


def _paths(contents: Contents, under: str = "", *, private: bool = False) -> list[str]:
    return sorted(
        path
        for shown in plan_layout(contents).albums
        for path in [str(shown.directory)]
        if shown.private == private and path.startswith(under)
    )


class TestEventLengthDir:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("2024-07-14 - Lake", "1-day"),
            ("2024-07-14--2024-07-15 - Lake", "2-to-6-days"),
            ("2024-07-14--2024-07-19 - Lake", "2-to-6-days"),
            ("2024-07-14--2024-07-20 - Lake", "7-days-or-more"),
            ("2024-07 - Lake", "1-day"),
            ("2024 - Lake", "1-day"),
            ("2024-07--2024-08 - Lake", "7-days-or-more"),
            ("Lake", "undated"),
        ],
    )
    def test_follows_the_days_of_the_name(self, name: str, expected: str) -> None:
        assert event_length_dir(name) == expected


class TestNamesInsideEvent:
    def test_leaves_out_the_series_that_repeats_the_title(self) -> None:
        assert names_inside_event(
            "2024-07-14 - Trip to Lisbon @ Portugal",
            {
                _A: "2024-07-14 - 01 - Trip to Lisbon - Lake @ Sintra [private]",
                _B: "2024-07-14 - 02 - Hiking - Hills",
                _C: "2024-07-15 - Home",
            },
        ) == {
            _A: "2024-07-14 - 01 - Lake @ Sintra [private]",
            _B: "2024-07-14 - 02 - Hiking - Hills",
            _C: "2024-07-15 - Home",
        }

    @pytest.mark.parametrize(
        ("others", "nested", "expected"),
        [
            pytest.param(
                {_B: "2024-07-14 - lake"},
                (),
                {_A: "2024-07-14 - 01 - Lake", _B: "2024-07-14 - 02 - lake"},
                id="two-albums-whatever-their-case",
            ),
            pytest.param(
                {_B: "2024-07-15 - Trip - Hills"},
                ("2024-07-14 - Lake",),
                {_A: "2024-07-14 - 01 - Lake", _B: "2024-07-15 - Hills"},
                id="a-nested-event-and-the-others-stay-short",
            ),
            pytest.param(
                {_B: "2024-07-14 - Lake", _C: "2024-07-14 - 01 - Trip - Dinner"},
                (),
                {
                    _A: "2024-07-14 - 03 - Lake",
                    _B: "2024-07-14 - 02 - Lake",
                    _C: "2024-07-14 - 01 - Dinner",
                },
                id="after-the-parts-of-that-day",
            ),
        ],
    )
    def test_numbers_the_albums_left_with_one_name(
        self,
        others: dict[AlbumId, str],
        nested: tuple[str, ...],
        expected: dict[AlbumId, str],
    ) -> None:
        names = {_A: "2024-07-14 - Trip - Lake", **others}

        assert names_inside_event("2024-07 - Trip", names, nested) == expected

    def test_album_that_has_a_part_keeps_its_full_name(self) -> None:
        names = {
            _A: "2024-07-14 - 01 - Trip - Lake",
            _B: "2024-07-14 - 01 - Lake",
        }

        assert names_inside_event("2024-07 - Trip", names) == names


class TestPlanLayout:
    def test_event_is_shown_whole_inside_the_event_that_holds_it(self) -> None:
        contents = Contents(
            albums={_LAKE: "2024-07-14 - Lake", _HOME: "2024-08-01 - Home"},
            events={
                _TRIP: _event("2024-07-14 - Trip", events=(_DAY,)),
                _DAY: _event("2024-07-14 - Day out", albums=(_LAKE,)),
            },
            eras={},
            themes={},
            selections={},
        )

        assert _paths(contents) == [
            "events/1-day/2024-07-14 - Day out/2024-07-14 - Lake",
            "events/1-day/2024-07-14 - Trip/2024-07-14 - Day out/2024-07-14 - Lake",
            "timeline/2024/2024-07-14 - Trip/2024-07-14 - Day out/2024-07-14 - Lake",
            "timeline/2024/2024-08-01 - Home",
        ]

    def test_era_is_split_by_its_titled_periods_and_else_by_year(self) -> None:
        contents = Contents(
            albums={
                _A: "2021-12-30 - A",
                _B: "2023-05-01 - B",
                _C: "2022-01-02 - C",
            },
            events={_TRIP: _event("2021-12-31--2022-01-02 - Trip", albums=(_C,))},
            eras={
                _OSLO: _era(
                    "Oslo",
                    [
                        EraPeriod(dates="2021-11--2022-03", title="First winter"),
                        EraPeriod(dates="2023-04--"),
                    ],
                    albums=(_A, _B),
                    events=(_TRIP,),
                ),
            },
            themes={},
            selections={},
        )
        assert _paths(contents, "eras/") == [
            "eras/home/Oslo/2021-11 - First winter/2021-12-30 - A",
            (
                "eras/home/Oslo/2021-11 - First winter/"
                "2021-12-31--2022-01-02 - Trip/2022-01-02 - C"
            ),
            "eras/home/Oslo/2023/2023-05-01 - B",
        ]

    def test_what_a_private_event_holds_is_private_everywhere(self) -> None:
        contents = Contents(
            albums={_LAKE: "2024-07-14 - Lake", _HOME: "2024-08-01 - Home"},
            events={
                _SECRET: _event("2024-07-14 - Secret [private]", events=(_DAY,)),
                _DAY: _event("2024-07-14 - Day out", albums=(_LAKE,)),
            },
            eras={_OSLO: _era("Oslo", [EraPeriod(dates="2024")], events=(_SECRET,))},
            themes={},
            selections={},
        )

        assert _paths(contents) == ["timeline/2024/2024-08-01 - Home"]
        assert plan_layout(contents).private_ids == {_SECRET, _DAY, _LAKE}

    def test_private_era_leaves_its_albums_public_elsewhere(self) -> None:
        contents = Contents(
            albums={_HOME: "2024-08-01 - Home"},
            events={},
            eras={
                _OSLO: _era(
                    "Oslo [private]",
                    [EraPeriod(dates="2024")],
                    albums=(_HOME,),
                ),
            },
            themes={},
            selections={},
        )

        assert _paths(contents) == ["timeline/2024/2024-08-01 - Home"]
        assert _paths(contents, private=True) == [
            "eras/home/Oslo [private]/2024/2024-08-01 - Home",
        ]

    def test_albums_of_a_cycle_are_shown_without_it(self) -> None:
        contents = Contents(
            albums={_LAKE: "2024-07-14 - Lake"},
            events={
                _FIRST: _event("2024 - A", albums=(_LAKE,), events=(_SECOND,)),
                _SECOND: _event("2024 - B", events=(_FIRST,)),
            },
            eras={},
            themes={},
            selections={},
        )

        assert plan_layout(contents).cyclic_events == (_FIRST, _SECOND)
        assert _paths(contents) == ["timeline/2024/2024-07-14 - Lake"]

    def test_theme_shows_by_year_what_it_matched(self) -> None:
        contents = Contents(
            albums={_LAKE: "2023-07-14 - Lake", _HOME: "2024-08-01 - Home"},
            events={_TRIP: _event("2023-07-14 - Trip", albums=(_LAKE,))},
            eras={},
            themes={
                _BEST: NamedCollection(
                    "Hiking",
                    CollectionMetadata(
                        id=_BEST,
                        matched=ThemeMatches(albums=[_HOME], collections=[_TRIP]),
                    ),
                    theme_dirs=("Outdoors and sports",),
                ),
            },
            selections={},
        )

        theme = "themes/Outdoors and sports/Hiking"
        assert _paths(contents, "themes/") == [
            f"{theme}/2023/2023-07-14 - Trip/2023-07-14 - Lake",
            f"{theme}/2024/2024-08-01 - Home",
        ]

    def test_theme_shows_a_matched_event_whole(self) -> None:
        contents = Contents(
            albums={_LAKE: "2024-07-14 - Lake", _TOWN: "2024-07-15 - Town"},
            events={
                _TRIP: _event(
                    "2024-07-14--2024-07-15 - Trip",
                    albums=(_LAKE, _TOWN),
                ),
            },
            eras={},
            themes={
                _TRIPS: NamedCollection(
                    "Trips",
                    CollectionMetadata(
                        id=_TRIPS,
                        matched=ThemeMatches(collections=[_TRIP]),
                    ),
                    theme_dirs=("Places and trips",),
                ),
            },
            selections={},
        )

        trip = "themes/Places and trips/Trips/2024/2024-07-14--2024-07-15 - Trip"
        assert _paths(contents, "themes/") == [
            f"{trip}/2024-07-14 - Lake",
            f"{trip}/2024-07-15 - Town",
        ]

    def test_theme_shows_what_its_events_hold_inside_them_only(self) -> None:
        contents = Contents(
            albums={
                _LAKE: "2024-07-14 - Lake",
                _PEAK: "2024-07-15 - Peak",
                _HOME: "2024-08-01 - Home",
            },
            events={
                _TRIP: _event(
                    "2024-07-14--2024-07-15 - Trip",
                    albums=(_LAKE,),
                    events=(_CLIMB,),
                ),
                _CLIMB: _event("2024-07-15 - Climb", albums=(_PEAK,)),
            },
            eras={},
            themes={
                _BEST: NamedCollection(
                    "Hiking",
                    CollectionMetadata(
                        id=_BEST,
                        matched=ThemeMatches(
                            albums=[_LAKE, _HOME, _PEAK],
                            collections=[_TRIP, _CLIMB],
                        ),
                    ),
                    theme_dirs=("Outdoors and sports", "Hikes"),
                ),
            },
            selections={},
        )

        theme = "themes/Outdoors and sports/Hikes/Hiking/2024"
        trip = f"{theme}/2024-07-14--2024-07-15 - Trip"
        assert _paths(contents, "themes/") == [
            f"{trip}/2024-07-14 - Lake",
            f"{trip}/2024-07-15 - Climb/2024-07-15 - Peak",
            f"{theme}/2024-08-01 - Home",
        ]

    def test_selection_is_also_shown_in_what_it_is_of(self) -> None:
        def selection(
            name: str,
            of: CollectionId,
            period: str | None = None,
        ) -> NamedCollection:
            return NamedCollection(
                name,
                CollectionMetadata(
                    id=name,
                    of=SelectionSubject(collection=of, period=period),
                ),
            )

        contents = Contents(
            albums={_LAKE: "2024-07-14 - Lake"},
            events={_TRIP: _event("2024-07-14 - Trip [private]", albums=(_LAKE,))},
            eras={
                _OSLO: _era("Oslo", [EraPeriod(dates="2024-05--", title="Summer")]),
            },
            themes={},
            selections={
                CollectionId("a"): selection("Best of the trip", _TRIP),
                CollectionId("b"): selection("Best of Oslo", _OSLO),
                CollectionId("c"): selection("Best of the summer", _OSLO, "Summer"),
            },
        )

        shown = {
            (str(s.directory), s.private) for s in plan_layout(contents).selections
        }

        assert shown == {
            ("selections/Best of the trip", False),
            ("timeline/2024/2024-07-14 - Trip [private]/Best of the trip", True),
            ("events/1-day/2024-07-14 - Trip [private]/Best of the trip", True),
            ("selections/Best of Oslo", False),
            ("eras/home/Oslo/Best of Oslo", False),
            ("selections/Best of the summer", False),
            ("eras/home/Oslo/2024-05 - Summer/Best of the summer", False),
        }

    def test_selection_shows_by_year_its_albums_and_events(self) -> None:
        contents = Contents(
            albums={
                _LAKE: "2024-07-14 - Lake",
                _PEAK: "2024-07-15 - Peak",
                _HOME: "2023-08-01 - Home",
                _TOWN: "2023-09-01 - Dinner [private]",
            },
            events={
                _TRIP: _event(
                    "2024-07-14--2024-07-15 - Trip",
                    albums=(_LAKE,),
                    events=(_CLIMB,),
                ),
                _CLIMB: _event("2024-07-15 - Climb", albums=(_PEAK,)),
            },
            eras={},
            themes={},
            selections={
                _BEST: NamedCollection(
                    "Best",
                    CollectionMetadata(
                        id=_BEST,
                        albums=[_LAKE, _HOME, _TOWN],
                        collections=[_TRIP, _CLIMB],
                    ),
                ),
            },
        )

        trip = "selections/Best/2024/2024-07-14--2024-07-15 - Trip"
        assert _paths(contents, "selections/") == [
            "selections/Best/2023/2023-08-01 - Home",
            f"{trip}/2024-07-14 - Lake",
            f"{trip}/2024-07-15 - Climb/2024-07-15 - Peak",
        ]
        assert _paths(contents, "selections/", private=True) == [
            "selections/Best/2023/2023-09-01 - Dinner [private]",
        ]

    def test_selection_of_an_event_it_holds_is_not_inside_itself(self) -> None:
        contents = Contents(
            albums={_LAKE: "2024-07-14 - Lake"},
            events={_TRIP: _event("2024-07-14 - Trip", albums=(_LAKE,))},
            eras={},
            themes={},
            selections={
                _BEST: NamedCollection(
                    "Best",
                    CollectionMetadata(
                        id=_BEST,
                        collections=[_TRIP],
                        of=SelectionSubject(collection=_TRIP),
                    ),
                ),
            },
        )

        assert {str(s.directory) for s in plan_layout(contents).selections} == {
            "selections/Best",
            "events/1-day/2024-07-14 - Trip/Best",
            "timeline/2024/2024-07-14 - Trip/Best",
        }
        assert _paths(contents, "selections/") == [
            "selections/Best/2024/2024-07-14 - Trip/2024-07-14 - Lake",
        ]

    def test_event_shows_the_gps_tracks_its_own_albums_link_to(self) -> None:
        lake, home = Path("2024-07-14 - Lake"), Path("2024-08-01 - Home")
        contents = Contents(
            albums={_LAKE: "2024-07-14 - Lake", _HOME: "2024-08-01 - Home"},
            events={
                _TRIP: _event("2024-07-14 - Trip", events=(_DAY,)),
                _DAY: _event("2024-07-14 - Day out", albums=(_LAKE,)),
            },
            eras={},
            themes={},
            selections={},
            gps_tracks={_LAKE: [lake], _HOME: [home]},
        )

        shown = plan_layout(contents).gps_tracks

        assert sorted(str(s.directory) for s in shown) == [
            f"events/1-day/2024-07-14 - Day out/gps-tracks/{lake}",
            f"events/1-day/2024-07-14 - Trip/2024-07-14 - Day out/gps-tracks/{lake}",
            f"timeline/2024/2024-07-14 - Trip/2024-07-14 - Day out/gps-tracks/{lake}",
        ]

    def test_people_have_their_albums_and_whole_the_events_that_are_all_theirs(
        self,
    ) -> None:
        contents = Contents(
            albums={
                _LAKE: "2024-07-14 - Lake",
                _PEAK: "2024-07-15 - Peak",
                _TOWN: "2024-07-20 - Town",
                _HOME: "2024-07-21 - Home",
                _ALONE: "2025-01-05 - Dinner [private]",
            },
            events={
                _TRIP: _event("2024-07-14--2024-07-15 - Trip", events=(_DAY, _CLIMB)),
                _DAY: _event("2024-07-14 - Day out", albums=(_LAKE,)),
                _CLIMB: _event("2024-07-15 - Climb", albums=(_PEAK,)),
                _OSLO: _event("2024-07-20--2024-07-21 - Oslo", albums=(_TOWN, _HOME)),
            },
            eras={},
            themes={},
            selections={},
            people={
                "Ada Lind": frozenset({_LAKE, _PEAK, _TOWN, _ALONE}),
                "Bo": frozenset(),
            },
            people_groups={"Paddlers": frozenset({_TOWN, _HOME})},
            people_group_members={"Paddlers": frozenset({_LAKE, _TOWN, _HOME})},
        )
        ada = "themes/People/By person/Ada Lind"
        trip = f"{ada}/2024/2024-07-14--2024-07-15 - Trip"

        group = "themes/People/By group/Paddlers/2024/2024-07-20--2024-07-21 - Oslo"
        anyone = "themes/People/By group member/Paddlers/2024"
        assert _paths(contents, "themes") == [
            f"{anyone}/2024-07-14 - Day out/2024-07-14 - Lake",
            f"{anyone}/2024-07-20--2024-07-21 - Oslo/2024-07-20 - Town",
            f"{anyone}/2024-07-20--2024-07-21 - Oslo/2024-07-21 - Home",
            f"{group}/2024-07-20 - Town",
            f"{group}/2024-07-21 - Home",
            f"{trip}/2024-07-14 - Day out/2024-07-14 - Lake",
            f"{trip}/2024-07-15 - Climb/2024-07-15 - Peak",
            f"{ada}/2024/2024-07-20 - Town",
        ]
        assert _paths(contents, "themes", private=True) == [
            f"{ada}/2025/2025-01-05 - Dinner [private]",
        ]

    def test_event_kept_for_an_album_is_shown_as_the_album(self) -> None:
        contents = Contents(
            albums={
                _LAKE: "2024-07-14 - Trip - Lake",
                _ALONE: "2024-08-01 - Home",
                _TRACKED: "2024-08-02 - Ride",
            },
            events={
                _TRIP: _event("2024-07-14 - Trip", events=(_DAY,)),
                _DAY: _event(
                    "2024-07-14 - Trip, Lake",
                    albums=(_LAKE,),
                    follows_album=True,
                ),
                CollectionId("home"): _event(
                    "2024-08-01 - Home",
                    albums=(_ALONE,),
                    follows_album=True,
                ),
                CollectionId("ride"): _event(
                    "2024-08-02 - Ride",
                    albums=(_TRACKED,),
                    follows_album=True,
                ),
            },
            eras={},
            themes={},
            selections={},
            gps_tracks={_TRACKED: [Path("ride")]},
        )

        assert _paths(contents, "timeline") == [
            "timeline/2024/2024-07-14 - Trip/2024-07-14 - Lake",
            "timeline/2024/2024-08-01 - Home",
            # Its GPS track is beside the album.
            "timeline/2024/2024-08-02 - Ride/2024-08-02 - Ride",
        ]
        assert "events/1-day/2024-08-01 - Home" in _paths(contents)
