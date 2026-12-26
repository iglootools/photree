import pytest

from photree.collection.store.protocol import (
    CollectionMetadata,
    ThemeFilter,
    ThemeMatches,
)
from photree.collection.theme_matches import compute_theme_matches

_ACTIVITIES = {
    "lake": frozenset({"hiking"}),
    "hills": frozenset({"hiking", "meal"}),
    "town": frozenset({"walk"}),
    "home": frozenset[str](),
}


def _theme(
    activities: list[str],
    *,
    albums: tuple[str, ...] = (),
    events: tuple[str, ...] = (),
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
            (["hiking"], ["lake", "hills"]),
            (["meal", "walk"], ["hills", "town"]),
            (["skiing"], []),
            ([], []),
        ],
        ids=["one", "either-of-two", "in-no-album", "empty-filter"],
    )
    def test_album_has_one_of_the_activities(
        self,
        activities: list[str],
        albums: list[str],
    ) -> None:
        matches = compute_theme_matches(_theme(activities), _ACTIVITIES, {})

        assert matches == ThemeMatches(albums=albums)

    def test_theme_without_a_filter_matches_nothing(self) -> None:
        theme = CollectionMetadata(id="theme")

        assert compute_theme_matches(theme, _ACTIVITIES, {}) is None

    def test_leaves_out_what_the_theme_lists_and_what_its_events_hold(self) -> None:
        events = {
            "trip": CollectionMetadata(id="trip", collections=["day"]),
            "day": CollectionMetadata(id="day", albums=["hills"]),
        }

        matches = compute_theme_matches(
            _theme(["hiking", "walk"], albums=("lake",), events=("trip",)),
            _ACTIVITIES,
            events,
        )

        assert matches == ThemeMatches(albums=["town"])
