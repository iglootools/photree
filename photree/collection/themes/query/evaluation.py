"""Work out which albums and events are in a theme."""

from collections.abc import Mapping

from photree.collection.membership import compute_held
from photree.collection.store.protocol import CollectionMetadata, ThemeMatches
from photree.collection.themes.query.conditions import read_conditions
from photree.collection.themes.query.exclusions import find_excluded
from photree.collection.themes.query.facts import AlbumFacts
from photree.foundation.ids import CollectionId


def compute_theme_matches(
    theme: CollectionMetadata,
    facts: AlbumFacts,
    events: Mapping[CollectionId, CollectionMetadata],
) -> ThemeMatches | None:
    """
    Return what the filter of *theme* matches, ``None`` when it has no filter.

    - An album or an event matches when it meets each condition and is not excluded.
    - What only narrows a filter matches nothing by itself.
    - The event a refresh keeps for an album is left to the album.
    - What is in an event that matches is left out: it is shown there.
    """
    wanted = theme.filter
    if wanted is None:
        return None
    if not (wanted.activities or wanted.regions or wanted.people_at_least is not None):
        return ThemeMatches()
    conditions = read_conditions(wanted)
    excluded = find_excluded(wanted, facts, events)
    found = [
        event_id
        for event_id, event in events.items()
        if event_id not in excluded and not event.follows_its_album
        for held in [compute_held([event_id], events)]
        for albums in [[a for a in facts.activities if a in held]]
        if all(c.met_by_event(event, albums, facts) for c in conditions)
    ]
    inside = compute_held(found, events)
    return ThemeMatches(
        albums=[
            album_id
            for album_id in facts.activities
            if album_id not in inside | excluded
            and all(c.met_by_album(album_id, facts) for c in conditions)
        ],
        collections=[event_id for event_id in found if event_id not in inside],
    )
