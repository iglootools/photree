import pytest

from photree.collection.store.protocol import (
    CollectionMetadata,
    ThemeFilter,
    ThemeMatches,
)
from photree.collection.theme_matches import compute_theme_matches
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId

_LAKE = AlbumId("lake")
_HILLS = AlbumId("hills")
_TOWN = AlbumId("town")
_HOME = AlbumId("home")
_TRIP = CollectionId("trip")
_DAY = CollectionId("day")
_PARTY = CollectionId("party")
_CLIMB = CollectionId("climb")
_HIKING = Activity("hiking")
_MEAL = Activity("meal")
_WALK = Activity("walk")
_SKIING = Activity("skiing")
_BIRTHDAY = Activity("birthday")
_TRAVEL = Activity("travel")

_ACTIVITIES = {
    _LAKE: frozenset({_HIKING}),
    _HILLS: frozenset({_HIKING, _MEAL}),
    _TOWN: frozenset({_WALK}),
    _HOME: frozenset[Activity](),
}


def _theme(
    activities: list[Activity],
    *,
    albums: tuple[AlbumId, ...] = (),
    events: tuple[CollectionId, ...] = (),
) -> CollectionMetadata:
    return CollectionMetadata(
        id="theme",
        filter=ThemeFilter(activities=activities),
        albums=list(albums),
        collections=list(events),
    )


class TestComputeThemeMatches:
    @pytest.mark.parametrize(
        ("activities", "albums"),
        [
            ([_HIKING], [_LAKE, _HILLS]),
            ([_MEAL, _WALK], [_HILLS, _TOWN]),
            ([_SKIING], []),
            ([], []),
        ],
        ids=["one", "either-of-two", "in-no-album", "empty-filter"],
    )
    def test_album_has_one_of_the_activities(
        self,
        activities: list[Activity],
        albums: list[AlbumId],
    ) -> None:
        matches = compute_theme_matches(_theme(activities), _ACTIVITIES, {})

        assert matches == ThemeMatches(albums=albums)

    def test_theme_without_a_filter_matches_nothing(self) -> None:
        theme = CollectionMetadata(id="theme")

        assert compute_theme_matches(theme, _ACTIVITIES, {}) is None

    def test_leaves_out_what_the_theme_lists_and_what_its_events_hold(self) -> None:
        events = {
            _TRIP: CollectionMetadata(id=_TRIP, collections=[_DAY]),
            _DAY: CollectionMetadata(id=_DAY, albums=[_HILLS]),
        }

        matches = compute_theme_matches(
            _theme([_HIKING, _WALK], albums=(_LAKE,), events=(_TRIP,)),
            _ACTIVITIES,
            events,
        )

        assert matches == ThemeMatches(albums=[_TOWN])

    def test_event_with_one_of_the_activities_matches_whole(self) -> None:
        events = {
            _TRIP: CollectionMetadata(
                id=_TRIP,
                activities=[_TRAVEL, _HIKING],
                albums=[_HILLS],
                collections=[_DAY],
            ),
            # Its own activities do not show it a second time, beside the trip.
            _DAY: CollectionMetadata(id=_DAY, activities=[_TRAVEL], albums=[_TOWN]),
            _PARTY: CollectionMetadata(id=_PARTY, activities=[_BIRTHDAY]),
        }

        matches = compute_theme_matches(
            _theme([_TRAVEL, _HIKING, _WALK]),
            _ACTIVITIES,
            events,
        )

        assert matches == ThemeMatches(albums=[_LAKE], collections=[_TRIP])

    @pytest.mark.parametrize(
        ("held", "expected"),
        [
            ([_LAKE], ThemeMatches(albums=[_HILLS], collections=[_CLIMB])),
            ([_LAKE, _HILLS], ThemeMatches(collections=[_CLIMB])),
            ([_LAKE, _TOWN], ThemeMatches(albums=[_LAKE, _HILLS])),
            ([_LAKE, _HOME], ThemeMatches(albums=[_LAKE, _HILLS])),
            ([], ThemeMatches(albums=[_LAKE, _HILLS])),
        ],
        ids=["one", "all", "another-activity", "none-at-all", "holds-nothing"],
    )
    def test_event_matches_whole_when_each_album_in_it_does(
        self,
        held: list[AlbumId],
        expected: ThemeMatches,
    ) -> None:
        events = {
            _CLIMB: CollectionMetadata(id=_CLIMB, collections=[_DAY]),
            _DAY: CollectionMetadata(id=_DAY, albums=held),
        }

        matches = compute_theme_matches(_theme([_HIKING]), _ACTIVITIES, events)

        assert matches == expected

    def test_leaves_out_an_event_it_lists_or_inside_one(self) -> None:
        events = {
            _TRIP: CollectionMetadata(
                id=_TRIP,
                activities=[_TRAVEL],
                collections=[_DAY],
            ),
            _DAY: CollectionMetadata(id=_DAY, activities=[_TRAVEL]),
        }

        matches = compute_theme_matches(_theme([_TRAVEL], events=(_TRIP,)), {}, events)

        assert matches == ThemeMatches()

    def test_activity_of_an_event_is_not_that_of_its_albums(self) -> None:
        events = {
            _TRIP: CollectionMetadata(
                id=_TRIP,
                activities=[_TRAVEL],
                albums=[_LAKE],
            ),
        }

        matches = compute_theme_matches(_theme([_TRAVEL, _WALK]), _ACTIVITIES, events)

        assert matches == ThemeMatches(albums=[_TOWN], collections=[_TRIP])

    def test_event_kept_for_an_album_is_left_to_the_album(self) -> None:
        events = {
            _DAY: CollectionMetadata(id=_DAY, albums=[_LAKE], automatic=True),
        }

        matches = compute_theme_matches(_theme([_HIKING]), _ACTIVITIES, events)

        assert matches == ThemeMatches(albums=[_LAKE, _HILLS])
