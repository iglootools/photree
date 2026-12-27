import pytest

from photree.collection.store.protocol import (
    CollectionMetadata,
    ThemeFilter,
    ThemeMatches,
)
from photree.collection.theme_matches import AlbumFacts, compute_theme_matches
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId, RegionId

_LAKE = AlbumId("lake")
_HILLS = AlbumId("hills")
_TOWN = AlbumId("town")
_HOME = AlbumId("home")
_TRIP = CollectionId("trip")
_DAY = CollectionId("day")
_PARTY = CollectionId("party")
_CLIMB = CollectionId("climb")
_TREK = CollectionId("trek")
_OUTING = CollectionId("outing")
_MIXED = CollectionId("mixed")
_ALPS = RegionId("alps")
_COAST = RegionId("coast")
_HIKING = Activity("hiking")
_MEAL = Activity("meal")
_WALK = Activity("walk")
_SKIING = Activity("skiing")
_BIRTHDAY = Activity("birthday")
_BACKPACKING = Activity("backpacking")
_TRAVEL = Activity("travel")

_FACTS = AlbumFacts(
    activities={
        _LAKE: frozenset({_HIKING}),
        _HILLS: frozenset({_HIKING, _MEAL}),
        _TOWN: frozenset({_WALK}),
        _HOME: frozenset[Activity](),
    },
    region_shares={
        _LAKE: {_ALPS: 1.0},
        _HILLS: {_ALPS: 0.3, _COAST: 0.3},
        _TOWN: {_COAST: 0.4},
    },
)


def _theme(
    activities: list[Activity],
    *,
    also: tuple[Activity, ...] = (),
    regions: tuple[RegionId, ...] = (),
    excluded: tuple[Activity, ...] = (),
    albums: tuple[AlbumId, ...] = (),
    events: tuple[CollectionId, ...] = (),
) -> CollectionMetadata:
    return CollectionMetadata(
        id="theme",
        filter=ThemeFilter(
            activities=activities,
            and_activities=list(also),
            regions=list(regions),
            excluded_activities=list(excluded),
        ),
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
        matches = compute_theme_matches(_theme(activities), _FACTS, {})

        assert matches == ThemeMatches(albums=albums)

    def test_theme_without_a_filter_matches_nothing(self) -> None:
        theme = CollectionMetadata(id="theme")

        assert compute_theme_matches(theme, _FACTS, {}) is None

    def test_leaves_out_what_the_theme_lists_and_what_its_events_hold(self) -> None:
        events = {
            _TRIP: CollectionMetadata(id=_TRIP, collections=[_DAY]),
            _DAY: CollectionMetadata(id=_DAY, albums=[_HILLS]),
        }

        matches = compute_theme_matches(
            _theme([_HIKING, _WALK], albums=(_LAKE,), events=(_TRIP,)),
            _FACTS,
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
            _FACTS,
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

        matches = compute_theme_matches(_theme([_HIKING]), _FACTS, events)

        assert matches == expected

    def test_one_of_the_and_activities_is_needed_too(self) -> None:
        events = {
            # A walk by itself, and all its albums are hikes.
            _TREK: CollectionMetadata(id=_TREK, activities=[_WALK], albums=[_LAKE]),
            _OUTING: CollectionMetadata(
                id=_OUTING,
                activities=[_WALK],
                albums=[_HOME],
            ),
        }

        matches = compute_theme_matches(
            _theme([_HIKING], also=(_MEAL, _WALK)),
            _FACTS,
            events,
        )

        assert matches == ThemeMatches(albums=[_HILLS], collections=[_TREK])

    def test_excluded_activity_leaves_out_albums_and_their_events(self) -> None:
        events = {
            # The hills are excluded: the event is not shown whole.
            _MIXED: CollectionMetadata(
                id=_MIXED,
                activities=[_HIKING],
                albums=[_TOWN, _HILLS],
            ),
        }

        matches = compute_theme_matches(
            _theme([_HIKING, _WALK], excluded=(_MEAL,)),
            _FACTS,
            events,
        )

        assert matches == ThemeMatches(albums=[_LAKE, _TOWN])

    def test_activity_excluded_by_an_event_leaves_out_what_is_in_it(self) -> None:
        events = {
            _TREK: CollectionMetadata(
                id=_TREK,
                activities=[_BACKPACKING],
                collections=[_DAY],
            ),
            _DAY: CollectionMetadata(
                id=_DAY,
                activities=[_HIKING],
                albums=[_LAKE],
            ),
        }

        matches = compute_theme_matches(
            _theme([_HIKING], excluded=(_BACKPACKING,)),
            _FACTS,
            events,
        )

        assert matches == ThemeMatches(albums=[_HILLS])

    def test_leaves_out_an_event_it_lists_or_inside_one(self) -> None:
        events = {
            _TRIP: CollectionMetadata(
                id=_TRIP,
                activities=[_TRAVEL],
                collections=[_DAY],
            ),
            _DAY: CollectionMetadata(id=_DAY, activities=[_TRAVEL]),
        }

        matches = compute_theme_matches(
            _theme([_TRAVEL], events=(_TRIP,)),
            AlbumFacts(),
            events,
        )

        assert matches == ThemeMatches()

    def test_activity_of_an_event_is_not_that_of_its_albums(self) -> None:
        events = {
            _TRIP: CollectionMetadata(
                id=_TRIP,
                activities=[_TRAVEL],
                albums=[_LAKE],
            ),
        }

        matches = compute_theme_matches(_theme([_TRAVEL, _WALK]), _FACTS, events)

        assert matches == ThemeMatches(albums=[_TOWN], collections=[_TRIP])

    @pytest.mark.parametrize(
        ("activities", "regions", "albums"),
        [
            ([], (_ALPS,), [_LAKE]),
            ([], (_ALPS, _COAST), [_LAKE, _HILLS]),
            ([_MEAL], (_ALPS, _COAST), [_HILLS]),
            ([_WALK], (_ALPS,), []),
        ],
        ids=["one", "in-several-together", "and-an-activity", "one-of-the-two-only"],
    )
    def test_album_is_mostly_in_the_regions(
        self,
        activities: list[Activity],
        regions: tuple[RegionId, ...],
        albums: list[AlbumId],
    ) -> None:
        matches = compute_theme_matches(_theme(activities, regions=regions), _FACTS, {})

        assert matches == ThemeMatches(albums=albums)

    @pytest.mark.parametrize(
        ("held", "matched"),
        [
            ([_LAKE, _TOWN], [_TRIP]),
            ([_LAKE, _HOME], [_TRIP]),
            ([_TOWN, _HOME], []),
            ([_HOME], []),
        ],
        ids=["half", "others-located-nowhere", "elsewhere", "nowhere"],
    )
    def test_event_is_where_half_of_its_albums_are(
        self,
        held: list[AlbumId],
        matched: list[CollectionId],
    ) -> None:
        events = {
            _TRIP: CollectionMetadata(
                id=_TRIP,
                activities=[_TRAVEL],
                collections=[_DAY],
            ),
            _DAY: CollectionMetadata(id=_DAY, albums=held),
        }

        matches = compute_theme_matches(
            _theme([_TRAVEL], regions=(_ALPS,)),
            _FACTS,
            events,
        )

        assert matches == ThemeMatches(collections=matched)

    def test_event_kept_for_an_album_is_left_to_the_album(self) -> None:
        events = {
            _DAY: CollectionMetadata(id=_DAY, albums=[_LAKE], automatic=True),
        }

        matches = compute_theme_matches(_theme([], regions=(_ALPS,)), _FACTS, events)

        assert matches == ThemeMatches(albums=[_LAKE])
