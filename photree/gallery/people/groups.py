"""The groups of people of a gallery: which albums are theirs."""

from collections.abc import Collection, Iterable, Mapping

from photree.album.people.groups import PeopleGroup
from photree.foundation.ids import PersonId


def find_group_albums[A](
    groups: Iterable[PeopleGroup],
    attendance: Mapping[A, Collection[PersonId]],
) -> dict[str, frozenset[A]]:
    """Return the albums of each group, by its name; *attendance* is who was in each."""
    return {
        group.name: frozenset(
            a for a, people in attendance.items() if group.met(people)
        )
        for group in groups
    }


def find_group_member_albums[A](
    groups: Iterable[PeopleGroup],
    attendance: Mapping[A, Collection[PersonId]],
) -> dict[str, frozenset[A]]:
    """Return the albums with anyone of each group, however few of them."""
    return {
        group.name: frozenset(
            a for a, people in attendance.items() if not members.isdisjoint(people)
        )
        for group in groups
        for members in [frozenset(group.people)]
    }
