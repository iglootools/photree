"""Read what the filters of themes look at, from the files of the albums."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from photree.collection.store.protocol import CollectionMetadata
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId
from photree.gps_track.links import load_album_activities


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
