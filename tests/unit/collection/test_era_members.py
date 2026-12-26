from photree.collection.era_members import (
    EraMembers,
    build_timeline,
    compute_era_members,
)
from photree.collection.era_settings import parse_period
from photree.collection.store.protocol import CollectionMetadata

_TIMELINE = build_timeline(
    {
        "trip": CollectionMetadata(id="trip", albums=["hike"], collections=["night"]),
        "night": CollectionMetadata(id="night"),
        "someday": CollectionMetadata(id="someday"),
    },
    {
        "hike": "2024-07-14",
        "lake": "2024-08-02",
        "winter": "2024-12-20--2025-01-05",
        "early": "2024-06-30",
    },
    {"trip": "2024-07-10--2024-09-20", "night": "2024-07-15"},
)


def _members(*periods: str) -> EraMembers:
    return compute_era_members([parse_period(p) for p in periods], _TIMELINE)


def test_holds_what_starts_during_the_period_whole() -> None:
    assert _members("2024-07--2024-08") == EraMembers(("lake",), ("trip",))
    assert _members("2024-12") == EraMembers(("winter",), ())


def test_what_started_before_the_period_is_left_out() -> None:
    assert _members("2024-07-11--2024-07-31") == EraMembers((), ())
    assert _members("2025") == EraMembers((), ())


def test_members_of_an_event_are_only_in_the_event() -> None:
    members = _members("2024--")

    assert members.albums == ("early", "lake", "winter")
    assert members.events == ("trip",)


def test_gathers_every_period_in_the_order_of_their_dates() -> None:
    assert _members("2024-12", "2024-06") == EraMembers(("early", "winter"), ())
