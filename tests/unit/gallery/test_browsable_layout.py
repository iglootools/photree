from pathlib import Path

import pytest

from photree.collection.store.protocol import (
    CollectionMetadata,
    EraPeriod,
    SelectionSubject,
    ThemeMatches,
    Thread,
)
from photree.gallery.browsable_layout import (
    Contents,
    NamedCollection,
    event_length_dir,
    names_inside_event,
    plan_layout,
)


def _event(
    name: str,
    *,
    albums: tuple[str, ...] = (),
    events: tuple[str, ...] = (),
) -> NamedCollection:
    return NamedCollection(
        name,
        CollectionMetadata(id=name, albums=list(albums), collections=list(events)),
    )


def _era(
    name: str,
    periods: list[EraPeriod],
    *,
    albums: tuple[str, ...] = (),
    events: tuple[str, ...] = (),
) -> NamedCollection:
    return NamedCollection(
        name,
        CollectionMetadata(
            id=name,
            thread=Thread.PLACE,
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
                "a": "2024-07-14 - 01 - Trip to Lisbon - Lake @ Sintra [private]",
                "b": "2024-07-14 - 02 - Hiking - Hills",
                "c": "2024-07-15 - Home",
            },
        ) == {
            "a": "2024-07-14 - 01 - Lake @ Sintra [private]",
            "b": "2024-07-14 - 02 - Hiking - Hills",
            "c": "2024-07-15 - Home",
        }

    @pytest.mark.parametrize(
        ("others", "nested", "expected"),
        [
            pytest.param(
                {"b": "2024-07-14 - lake"},
                (),
                {"a": "2024-07-14 - 01 - Lake", "b": "2024-07-14 - 02 - lake"},
                id="two-albums-whatever-their-case",
            ),
            pytest.param(
                {"b": "2024-07-15 - Trip - Hills"},
                ("2024-07-14 - Lake",),
                {"a": "2024-07-14 - 01 - Lake", "b": "2024-07-15 - Hills"},
                id="a-nested-event-and-the-others-stay-short",
            ),
            pytest.param(
                {"b": "2024-07-14 - Lake", "c": "2024-07-14 - 01 - Trip - Dinner"},
                (),
                {
                    "a": "2024-07-14 - 03 - Lake",
                    "b": "2024-07-14 - 02 - Lake",
                    "c": "2024-07-14 - 01 - Dinner",
                },
                id="after-the-parts-of-that-day",
            ),
        ],
    )
    def test_numbers_the_albums_left_with_one_name(
        self,
        others: dict[str, str],
        nested: tuple[str, ...],
        expected: dict[str, str],
    ) -> None:
        names = {"a": "2024-07-14 - Trip - Lake", **others}

        assert names_inside_event("2024-07 - Trip", names, nested) == expected

    def test_album_that_has_a_part_keeps_its_full_name(self) -> None:
        names = {
            "a": "2024-07-14 - 01 - Trip - Lake",
            "b": "2024-07-14 - 01 - Lake",
        }

        assert names_inside_event("2024-07 - Trip", names) == names


class TestPlanLayout:
    def test_event_is_shown_whole_inside_the_event_that_holds_it(self) -> None:
        contents = Contents(
            albums={"lake": "2024-07-14 - Lake", "home": "2024-08-01 - Home"},
            events={
                "trip": _event("2024-07-14 - Trip", events=("day",)),
                "day": _event("2024-07-14 - Day out", albums=("lake",)),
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
                "a": "2021-12-30 - A",
                "b": "2023-05-01 - B",
                "c": "2022-01-02 - C",
            },
            events={"trip": _event("2021-12-31--2022-01-02 - Trip", albums=("c",))},
            eras={
                "oslo": _era(
                    "Oslo",
                    [
                        EraPeriod(dates="2021-11--2022-03", title="First winter"),
                        EraPeriod(dates="2023-04--"),
                    ],
                    albums=("a", "b"),
                    events=("trip",),
                ),
            },
            themes={},
            selections={},
        )
        assert _paths(contents, "eras/") == [
            "eras/place/Oslo/2021-11 - First winter/2021-12-30 - A",
            (
                "eras/place/Oslo/2021-11 - First winter/"
                "2021-12-31--2022-01-02 - Trip/2022-01-02 - C"
            ),
            "eras/place/Oslo/2023/2023-05-01 - B",
        ]

    def test_what_a_private_event_holds_is_private_everywhere(self) -> None:
        contents = Contents(
            albums={"lake": "2024-07-14 - Lake", "home": "2024-08-01 - Home"},
            events={
                "secret": _event("2024-07-14 - Secret [private]", events=("day",)),
                "day": _event("2024-07-14 - Day out", albums=("lake",)),
            },
            eras={"oslo": _era("Oslo", [EraPeriod(dates="2024")], events=("secret",))},
            themes={},
            selections={},
        )

        assert _paths(contents) == ["timeline/2024/2024-08-01 - Home"]
        assert plan_layout(contents).private_ids == {"secret", "day", "lake"}

    def test_private_era_leaves_its_albums_public_elsewhere(self) -> None:
        contents = Contents(
            albums={"home": "2024-08-01 - Home"},
            events={},
            eras={
                "x": _era(
                    "Oslo [private]",
                    [EraPeriod(dates="2024")],
                    albums=("home",),
                ),
            },
            themes={},
            selections={},
        )

        assert _paths(contents) == ["timeline/2024/2024-08-01 - Home"]
        assert _paths(contents, private=True) == [
            "eras/place/Oslo [private]/2024/2024-08-01 - Home",
        ]

    def test_albums_of_a_cycle_are_shown_without_it(self) -> None:
        contents = Contents(
            albums={"lake": "2024-07-14 - Lake"},
            events={
                "a": _event("2024 - A", albums=("lake",), events=("b",)),
                "b": _event("2024 - B", events=("a",)),
            },
            eras={},
            themes={},
            selections={},
        )

        assert plan_layout(contents).cyclic_events == ("a", "b")
        assert _paths(contents) == ["timeline/2024/2024-07-14 - Lake"]

    def test_theme_shows_by_year_what_it_lists_and_what_it_matched(self) -> None:
        contents = Contents(
            albums={"lake": "2023-07-14 - Lake", "home": "2024-08-01 - Home"},
            events={"trip": _event("2023-07-14 - Trip", albums=("lake",))},
            eras={},
            themes={
                "best": NamedCollection(
                    "Hiking",
                    CollectionMetadata(
                        id="best",
                        collections=["trip"],
                        matched=ThemeMatches(albums=["home"]),
                    ),
                ),
            },
            selections={},
        )

        assert _paths(contents, "themes/") == [
            "themes/Hiking/2023/2023-07-14 - Trip/2023-07-14 - Lake",
            "themes/Hiking/2024/2024-08-01 - Home",
        ]

    def test_theme_shows_what_its_events_hold_inside_them_only(self) -> None:
        contents = Contents(
            albums={
                "lake": "2024-07-14 - Lake",
                "peak": "2024-07-15 - Peak",
                "home": "2024-08-01 - Home",
            },
            events={
                "trip": _event(
                    "2024-07-14--2024-07-15 - Trip",
                    albums=("lake",),
                    events=("climb",),
                ),
                "climb": _event("2024-07-15 - Climb", albums=("peak",)),
            },
            eras={},
            themes={
                "best": NamedCollection(
                    "Hiking",
                    CollectionMetadata(
                        id="best",
                        albums=["lake", "home"],
                        collections=["trip", "climb"],
                        matched=ThemeMatches(albums=["peak"]),
                    ),
                ),
            },
            selections={},
        )

        trip = "themes/Hiking/2024/2024-07-14--2024-07-15 - Trip"
        assert _paths(contents, "themes/") == [
            f"{trip}/2024-07-14 - Lake",
            f"{trip}/2024-07-15 - Climb/2024-07-15 - Peak",
            "themes/Hiking/2024/2024-08-01 - Home",
        ]

    def test_selection_is_also_shown_in_what_it_is_of(self) -> None:
        def selection(name: str, of: str, period: str | None = None) -> NamedCollection:
            return NamedCollection(
                name,
                CollectionMetadata(
                    id=name,
                    of=SelectionSubject(collection=of, period=period),
                ),
            )

        contents = Contents(
            albums={"lake": "2024-07-14 - Lake"},
            events={"trip": _event("2024-07-14 - Trip [private]", albums=("lake",))},
            eras={
                "Oslo": _era("Oslo", [EraPeriod(dates="2024-05--", title="Summer")]),
            },
            themes={},
            selections={
                "a": selection("Best of the trip", "trip"),
                "b": selection("Best of Oslo", "Oslo"),
                "c": selection("Best of the summer", "Oslo", "Summer"),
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
            ("eras/place/Oslo/Best of Oslo", False),
            ("selections/Best of the summer", False),
            ("eras/place/Oslo/2024-05 - Summer/Best of the summer", False),
        }

    def test_event_shows_the_gps_tracks_its_own_albums_link_to(self) -> None:
        lake, home = Path("2024-07-14 - Lake"), Path("2024-08-01 - Home")
        contents = Contents(
            albums={"lake": "2024-07-14 - Lake", "home": "2024-08-01 - Home"},
            events={
                "trip": _event("2024-07-14 - Trip", events=("day",)),
                "day": _event("2024-07-14 - Day out", albums=("lake",)),
            },
            eras={},
            themes={},
            selections={},
            gps_tracks={"lake": [lake], "home": [home]},
        )

        shown = plan_layout(contents).gps_tracks

        assert sorted(str(s.directory) for s in shown) == [
            f"events/1-day/2024-07-14 - Day out/gps-tracks/{lake}",
            f"events/1-day/2024-07-14 - Trip/2024-07-14 - Day out/gps-tracks/{lake}",
            f"timeline/2024/2024-07-14 - Trip/2024-07-14 - Day out/gps-tracks/{lake}",
        ]
