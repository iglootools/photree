"""What the filter of a theme leaves out, whatever else it asks for."""

from collections.abc import Mapping

from photree.collection.membership import compute_held
from photree.collection.store.protocol import (
    CollectionMetadata,
    MemberId,
    ThemeFilter,
)
from photree.collection.themes.query.facts import AlbumFacts
from photree.foundation.ids import CollectionId


def find_excluded(
    wanted: ThemeFilter,
    facts: AlbumFacts,
    events: Mapping[CollectionId, CollectionMetadata],
) -> frozenset[MemberId]:
    """
    Return the albums and events that the filter *wanted* leaves out.

    - What has an excluded activity.
    - What is in an event that has one.
    - What is in an excluded era.
    - An event with one of these in it, since a theme shows an event whole.
    """
    unwanted = set(wanted.excluded_activities)
    if not unwanted and not wanted.excluded_eras:
        return frozenset()
    outer = [
        i for i, e in events.items() if not unwanted.isdisjoint(e.activities or ())
    ]
    left_out = {
        *outer,
        *compute_held(outer, events),
        *(i for i, found in facts.activities.items() if not unwanted.isdisjoint(found)),
        *(i for era in wanted.excluded_eras for i in facts.eras.get(era, ())),
    }
    return frozenset(
        {
            *left_out,
            *(i for i in events if not left_out.isdisjoint(compute_held([i], events))),
        },
    )
