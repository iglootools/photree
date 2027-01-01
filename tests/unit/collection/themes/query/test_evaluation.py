import pytest

from photree.collection.store.protocol import (
    CollectionMetadata,
    ThemeFilter,
    ThemeMatches,
)
from photree.collection.themes.query.evaluation import compute_theme_matches
from photree.collection.themes.query.facts import AlbumFacts
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId, PersonId, RegionId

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
_YOUTH = CollectionId("youth")
_TRAVELS = CollectionId("travels")
_HIKING = Activity("hiking")
_MEAL = Activity("meal")
_WALK = Activity("walk")
_SKIING = Activity("skiing")
_BIRTHDAY = Activity("birthday")
_BACKPACKING = Activity("backpacking")
_TRAVEL = Activity("travel")

_ADA, _BO, _CY, _DI = map(PersonId, ("ada", "bo", "cy", "di"))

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
    eras={
        _YOUTH: frozenset({_LAKE, _DAY}),
        _TRAVELS: frozenset({_TRIP, _HILLS}),
    },
    people={_LAKE: 12, _HILLS: 3, _HOME: 10},
    attendance={
        _LAKE: frozenset({_ADA, _BO}),
        _HILLS: frozenset({_ADA, _CY}),
        _TOWN: frozenset({_CY}),
    },
    groups={
        "Paddlers": frozenset({_ADA, _BO}),
        "Neighbours": frozenset({_ADA, _CY}),
        "Team": frozenset({_DI}),
    },
)


def _theme(
    activities: list[Activity],
    *,
    also: tuple[Activity, ...] = (),
    regions: tuple[RegionId, ...] = (),
    excluded: tuple[Activity, ...] = (),
    eras: tuple[CollectionId, ...] = (),
    excluded_eras: tuple[CollectionId, ...] = (),
    people: int | None = None,
    groups: tuple[str, ...] = (),
    group_people: int | None = None,
) -> CollectionMetadata:
    return CollectionMetadata(
        id="theme",
        filter=ThemeFilter(
            activities=activities,
            and_activities=list(also),
            regions=list(regions),
            excluded_activities=list(excluded),
            eras=list(eras),
            excluded_eras=list(excluded_eras),
            people_at_least=people,
            groups=list(groups),
            group_people_at_least=group_people,
        ),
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

    @pytest.mark.parametrize(
        ("activities", "groups", "at_least", "albums"),
        [
            ([], ("Paddlers",), None, [_LAKE, _HILLS]),
            ([_MEAL], ("Paddlers",), None, [_HILLS]),
            ([], ("Paddlers",), 2, [_LAKE]),
            # Ada is in both, and counts once.
            ([], ("Paddlers", "Neighbours"), 2, [_LAKE, _HILLS]),
            ([], ("Paddlers", "Neighbours"), 3, []),
            ([], ("Team",), None, []),
        ],
        ids=["someone", "activity-too", "two", "of-either", "once-each", "nobody"],
    )
    def test_album_has_enough_people_of_the_groups(
        self,
        activities: list[Activity],
        groups: tuple[str, ...],
        at_least: int | None,
        albums: list[AlbumId],
    ) -> None:
        theme = _theme(activities, groups=groups, group_people=at_least)

        assert compute_theme_matches(theme, _FACTS, {}) == ThemeMatches(albums=albums)

    @pytest.mark.parametrize(
        ("held", "whole"),
        [([_LAKE, _HILLS], True), ([_LAKE, _HOME], False), ([], False)],
        ids=["each-album", "only-one", "without-albums"],
    )
    def test_event_is_whole_when_someone_was_in_each_album(
        self,
        held: list[AlbumId],
        *,
        whole: bool,
    ) -> None:
        event = CollectionMetadata(id=_TRIP, albums=held)

        matches = compute_theme_matches(
            _theme([], groups=("Paddlers",)),
            _FACTS,
            {_TRIP: event},
        )

        assert matches is not None
        assert (matches.collections == [_TRIP]) is whole

    @pytest.mark.parametrize(
        ("activities", "people", "albums"),
        [([], 10, [_LAKE, _HOME]), ([_HIKING], 10, [_LAKE]), ([_HIKING], 13, [])],
        ids=["any-activity", "both-needed", "in-no-album"],
    )
    def test_album_has_enough_people(
        self,
        activities: list[Activity],
        people: int,
        albums: list[AlbumId],
    ) -> None:
        matches = compute_theme_matches(_theme(activities, people=people), _FACTS, {})

        assert matches == ThemeMatches(albums=albums)

    def test_event_has_as_many_people_as_its_fullest_album(self) -> None:
        events = {
            _PARTY: CollectionMetadata(
                id=_PARTY,
                activities=[_BIRTHDAY],
                albums=[_LAKE, _HILLS],
            ),
            _DAY: CollectionMetadata(
                id=_DAY,
                activities=[_BIRTHDAY],
                albums=[_TOWN],
            ),
        }

        matches = compute_theme_matches(_theme([_BIRTHDAY], people=10), _FACTS, events)

        assert matches == ThemeMatches(collections=[_PARTY])

    def test_theme_without_a_filter_matches_nothing(self) -> None:
        theme = CollectionMetadata(id="theme")

        assert compute_theme_matches(theme, _FACTS, {}) is None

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
            _DAY: CollectionMetadata(id=_DAY, albums=[_LAKE], follows_album=True),
        }

        matches = compute_theme_matches(_theme([], regions=(_ALPS,)), _FACTS, events)

        assert matches == ThemeMatches(albums=[_LAKE])

    @pytest.mark.parametrize(
        ("eras", "excluded_eras", "albums"),
        [
            ((_YOUTH,), (), [_LAKE]),
            ((_YOUTH, _TRAVELS), (), [_LAKE, _HILLS]),
            ((), (_YOUTH,), [_HILLS]),
            ((_YOUTH,), (_YOUTH,), []),
        ],
        ids=["one", "either-of-two", "excluded", "both"],
    )
    def test_album_is_in_the_eras(
        self,
        eras: tuple[CollectionId, ...],
        excluded_eras: tuple[CollectionId, ...],
        albums: list[AlbumId],
    ) -> None:
        theme = _theme([_HIKING], eras=eras, excluded_eras=excluded_eras)

        assert compute_theme_matches(theme, _FACTS, {}) == ThemeMatches(albums=albums)

    @pytest.mark.parametrize(
        ("eras", "excluded_eras", "events"),
        [((_YOUTH,), (), [_DAY]), ((), (_YOUTH,), [_TRIP])],
        ids=["during", "outside"],
    )
    def test_event_is_in_the_eras(
        self,
        eras: tuple[CollectionId, ...],
        excluded_eras: tuple[CollectionId, ...],
        events: list[CollectionId],
    ) -> None:
        theme = _theme([_TRAVEL], eras=eras, excluded_eras=excluded_eras)
        travels = {
            event_id: CollectionMetadata(id=event_id, activities=[_TRAVEL])
            for event_id in (_TRIP, _DAY)
        }

        matches = compute_theme_matches(theme, _FACTS, travels)

        assert matches == ThemeMatches(collections=events)
