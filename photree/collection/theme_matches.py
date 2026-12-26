"""Work out which albums a theme's filter matches."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from photree.album.store.curated import load_activity_types
from photree.collection.membership import reachable_collections
from photree.collection.store.protocol import CollectionMetadata, ThemeMatches


def compute_theme_matches(
    theme: CollectionMetadata,
    activities: Mapping[str, frozenset[str]],
    events: Mapping[str, CollectionMetadata],
) -> ThemeMatches | None:
    """
    Return what the filter of *theme* matches, ``None`` when it has no filter.

    An album matches when it has one of the filter's activities: *activities*
    holds those of each album. What the theme lists already, and what is in an
    event it lists, is left out: it is shown there.
    """
    if theme.filter is None:
        return None
    nested = {event_id: event.collections for event_id, event in events.items()}
    listed = set(theme.albums).union(
        *(
            events[inside].albums
            for event_id in theme.collections
            for inside in reachable_collections(event_id, nested)
            if inside in events
        ),
    )
    return ThemeMatches(
        albums=[
            album_id
            for album_id, types in activities.items()
            if album_id not in listed and not types.isdisjoint(theme.filter.activities)
        ],
    )


def load_theme_activities(
    album_dirs: Mapping[str, Path],
    themes: Sequence[CollectionMetadata],
) -> dict[str, frozenset[str]]:
    """
    Return the activities of each album, by ID, for the filters of *themes*.

    They are a file per album, so none is read when no theme has a filter.
    """
    return (
        {
            album_id: load_activity_types(album_dir)
            for album_id, album_dir in album_dirs.items()
        }
        if any(theme.filter is not None for theme in themes)
        else {}
    )
