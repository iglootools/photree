"""Work out which albums and events a theme's filter matches."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from photree.collection.membership import compute_held
from photree.collection.store.protocol import CollectionMetadata, ThemeMatches
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId
from photree.gps_track.links import load_album_activities


def _event_matches(
    event: CollectionMetadata,
    wanted: Sequence[Activity],
    activities: Mapping[AlbumId, frozenset[Activity]],
    events: Mapping[CollectionId, CollectionMetadata],
) -> bool:
    """Whether *event*, or else each of the albums it holds, has one of *wanted*."""
    held = compute_held([event.id], events)
    albums = [album_id for album_id in activities if album_id in held]
    return not set(event.activities or ()).isdisjoint(wanted) or (
        bool(albums)
        and all(not activities[album_id].isdisjoint(wanted) for album_id in albums)
    )


def compute_theme_matches(
    theme: CollectionMetadata,
    activities: Mapping[AlbumId, frozenset[Activity]],
    events: Mapping[CollectionId, CollectionMetadata],
) -> ThemeMatches | None:
    """
    Return what the filter of *theme* matches, ``None`` when it has no filter.

    An album or an event matches when it has one of the filter's activities:
    *activities* holds those of each album, and an event has its own, or matches
    when each album in it has one that is looked for; the one a refresh keeps for
    an album is left to the album. What the theme lists already is left out, and
    so is what is in an event that it lists or that matches: it is shown there.
    """
    if theme.filter is None:
        return None
    wanted = theme.filter.activities
    listed = {*theme.albums, *theme.collections}
    shown = listed | compute_held(theme.collections, events)
    found = [
        event_id
        for event_id, event in events.items()
        if event_id not in shown
        and not event.is_automatic
        and _event_matches(event, wanted, activities, events)
    ]
    inside = compute_held(found, events)
    return ThemeMatches(
        albums=[
            album_id
            for album_id, types in activities.items()
            if album_id not in shown | inside and not types.isdisjoint(wanted)
        ],
        collections=[event_id for event_id in found if event_id not in inside],
    )


def load_theme_activities(
    gallery_dir: Path,
    album_dirs: Mapping[AlbumId, Path],
    themes: Sequence[CollectionMetadata],
) -> dict[AlbumId, frozenset[Activity]]:
    """
    Return the activities of each album, by ID, for the filters of *themes*.

    They are a file per album and per GPS track, so none is read when no theme has
    a filter.
    """
    return (
        load_album_activities(gallery_dir, album_dirs)
        if any(theme.filter is not None for theme in themes)
        else {}
    )
