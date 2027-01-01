import pytest

from photree.collection.eras.members import (
    EraMembers,
    build_timeline,
    compute_era_contents,
    compute_era_date,
    compute_era_members,
)
from photree.collection.settings import parse_period
from photree.collection.store.protocol import CollectionMetadata, EraPeriod
from photree.foundation.ids import AlbumId, CollectionId

_HIKE = AlbumId("hike")
_LAKE = AlbumId("lake")
_WINTER = AlbumId("winter")
_EARLY = AlbumId("early")
_TRIP = CollectionId("trip")
_NIGHT = CollectionId("night")
_SOMEDAY = CollectionId("someday")

_EVENTS = {
    _TRIP: CollectionMetadata(id=_TRIP, albums=[_HIKE], collections=[_NIGHT]),
    _NIGHT: CollectionMetadata(id=_NIGHT),
    _SOMEDAY: CollectionMetadata(id=_SOMEDAY),
}

_TIMELINE = build_timeline(
    _EVENTS,
    {
        _HIKE: "2024-07-14",
        _LAKE: "2024-08-02",
        _WINTER: "2024-12-20--2025-01-05",
        _EARLY: "2024-06-30",
    },
    {_TRIP: "2024-07-10--2024-09-20", _NIGHT: "2024-07-15"},
)


def _members(*periods: str) -> EraMembers:
    return compute_era_members([parse_period(p) for p in periods], _TIMELINE)


def test_holds_what_starts_during_the_period_whole() -> None:
    assert _members("2024-07--2024-08") == EraMembers((_LAKE,), (_TRIP,))
    assert _members("2024-12") == EraMembers((_WINTER,), ())


def test_what_started_before_the_period_is_left_out() -> None:
    assert _members("2024-07-11--2024-07-31") == EraMembers((), ())
    assert _members("2025") == EraMembers((), ())


def test_members_of_an_event_are_only_in_the_event() -> None:
    members = _members("2024--")

    assert members.albums == (_EARLY, _LAKE, _WINTER)
    assert members.events == (_TRIP,)


def test_gathers_every_period_in_the_order_of_their_dates() -> None:
    assert _members("2024-12", "2024-06") == EraMembers((_EARLY, _WINTER), ())


class TestComputeEraDate:
    @pytest.mark.parametrize(
        ("periods", "era_date"),
        [
            (["2024-07--2024-09"], "2024"),
            (["2024-07--2025-01-15"], "2024--2025"),
            (["2014--2016", "2009-09--2012-06"], "2009--2016"),
            (["2014-07-01--"], "2014--"),
            (["2009", "2014-07--"], "2009--"),
        ],
        ids=["one-year", "two-years", "several-periods", "open", "open-after-a-gap"],
    )
    def test_years_from_the_first_period_to_the_last(
        self,
        periods: list[str],
        era_date: str,
    ) -> None:
        assert compute_era_date([EraPeriod(dates=p) for p in periods]) == era_date


def test_contents_have_what_is_inside_the_events() -> None:
    summer, autumn = CollectionId("summer"), CollectionId("autumn")
    eras = {
        era_id: CollectionMetadata(id=era_id, periods=[parse_period(period)])
        for era_id, period in ((summer, "2024-07--2024-08"), (autumn, "2024-09"))
    }

    contents = compute_era_contents(eras, _EVENTS, _TIMELINE)

    assert contents == {
        summer: {_LAKE, _TRIP, _HIKE, _NIGHT},
        autumn: frozenset(),
    }
