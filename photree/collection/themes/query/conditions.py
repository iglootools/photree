"""
What the filter of a theme asks for: one class for each condition.

Each says when an album meets it, and when an event does. The two differ, since an
event is shown whole. An album or an event is in the theme when it meets them all,
and nothing excludes it (:mod:`photree.collection.themes.query.exclusions`).
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from photree.collection.store.protocol import CollectionMetadata, ThemeFilter
from photree.collection.themes.query.facts import AlbumFacts
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId, PersonId, RegionId

_IN_REGION = 0.5
"""The share of an album that has to be in a region."""

_ROUNDING = 1e-6
"""How far below it a share may be: that of an exact half is worked out as less."""


class Condition(Protocol):
    """Something an album or an event needs, to be in a theme."""

    def met_by_album(self, album_id: AlbumId, facts: AlbumFacts) -> bool:
        """Whether the album has what is needed."""
        ...

    def met_by_event(
        self,
        event: CollectionMetadata,
        albums: Sequence[AlbumId],
        facts: AlbumFacts,
    ) -> bool:
        """
        Whether *event* has what is needed.

        *albums* are those in it, and in the events it lists.
        """
        ...


@dataclass(frozen=True)
class HasActivity:
    """
    One of some activities.

    - An album has one.
    - An event has one itself, or each album in it has one.
    """

    one_of: frozenset[Activity]

    def met_by_album(self, album_id: AlbumId, facts: AlbumFacts) -> bool:
        """Whether the album has one of the activities."""
        return not self.one_of.isdisjoint(facts.activities.get(album_id, ()))

    def met_by_event(
        self,
        event: CollectionMetadata,
        albums: Sequence[AlbumId],
        facts: AlbumFacts,
    ) -> bool:
        """Whether the event has one itself, or each album in it."""
        return not self.one_of.isdisjoint(event.activities or ()) or (
            bool(albums) and all(self.met_by_album(a, facts) for a in albums)
        )


@dataclass(frozen=True)
class InRegions:
    """
    Some regions, taken together.

    - At least half of an album is in them.
    - At least half of the albums of an event are, of those located somewhere.
    """

    regions: tuple[RegionId, ...]

    def met_by_album(self, album_id: AlbumId, facts: AlbumFacts) -> bool:
        """Whether at least half of the album is in the regions."""
        return is_in_regions(facts.region_shares.get(album_id, {}), self.regions)

    def met_by_event(
        self,
        event: CollectionMetadata,  # noqa: ARG002
        albums: Sequence[AlbumId],
        facts: AlbumFacts,
    ) -> bool:
        """Whether at least half of its located albums are in the regions."""
        located = [a for a in albums if a in facts.region_shares]
        inside = [a for a in located if self.met_by_album(a, facts)]
        return bool(located) and 2 * len(inside) >= len(located)


def is_in_regions(
    shares: Mapping[RegionId, float],
    region_ids: Iterable[RegionId],
) -> bool:
    """Whether at least half of an album is in *region_ids*, taken together."""
    inside = sum(shares.get(region_id, 0) for region_id in region_ids)
    return inside >= _IN_REGION - _ROUNDING


@dataclass(frozen=True)
class DuringEras:
    """One of some eras: an album or an event is in the one it starts during."""

    one_of: tuple[CollectionId, ...]

    def met_by_album(self, album_id: AlbumId, facts: AlbumFacts) -> bool:
        """Whether the album is in one of the eras."""
        return any(album_id in facts.eras.get(era, ()) for era in self.one_of)

    def met_by_event(
        self,
        event: CollectionMetadata,
        albums: Sequence[AlbumId],  # noqa: ARG002
        facts: AlbumFacts,
    ) -> bool:
        """Whether the event is in one of the eras."""
        return any(event.id in facts.eras.get(era, ()) for era in self.one_of)


@dataclass(frozen=True)
class HasPeople:
    """
    A number of people, whoever they are.

    - An album has as many.
    - One album of an event does: the fullest tells how many came.
    """

    at_least: int

    def met_by_album(self, album_id: AlbumId, facts: AlbumFacts) -> bool:
        """Whether the album has enough people."""
        return facts.people.get(album_id, 0) >= self.at_least

    def met_by_event(
        self,
        event: CollectionMetadata,  # noqa: ARG002
        albums: Sequence[AlbumId],
        facts: AlbumFacts,
    ) -> bool:
        """Whether one album of the event has enough people."""
        return any(self.met_by_album(a, facts) for a in albums)


@dataclass(frozen=True)
class HasGroupPeople:
    """
    A number of the people of some groups, all the groups taken together.

    - An album names as many, and someone of two groups counts once.
    - Each album of an event does.
    """

    groups: tuple[str, ...]
    at_least: int = 1

    def met_by_album(self, album_id: AlbumId, facts: AlbumFacts) -> bool:
        """Whether enough of the people of the groups were in the album."""
        theirs = frozenset[PersonId]().union(
            *(facts.groups.get(name, ()) for name in self.groups),
        )
        there = facts.attendance.get(album_id, frozenset())
        return len(theirs & there) >= self.at_least

    def met_by_event(
        self,
        event: CollectionMetadata,  # noqa: ARG002
        albums: Sequence[AlbumId],
        facts: AlbumFacts,
    ) -> bool:
        """Whether enough of them were in each album of the event."""
        return bool(albums) and all(self.met_by_album(a, facts) for a in albums)


def read_conditions(wanted: ThemeFilter) -> tuple[Condition, ...]:
    """Return the conditions of the filter *wanted*, all of them needed."""
    return (
        *(
            HasActivity(frozenset(one_of))
            for one_of in (wanted.activities, wanted.and_activities)
            if one_of
        ),
        *([InRegions(tuple(wanted.regions))] if wanted.regions else ()),
        *([DuringEras(tuple(wanted.eras))] if wanted.eras else ()),
        *(
            [HasPeople(wanted.people_at_least)]
            if wanted.people_at_least is not None
            else ()
        ),
        *(
            [HasGroupPeople(tuple(wanted.groups), wanted.group_people_at_least or 1)]
            if wanted.groups
            else ()
        ),
    )
