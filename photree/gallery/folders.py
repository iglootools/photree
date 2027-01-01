"""Check the names of the folders a gallery files its content in."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from photree.album.store.album_discovery import has_media_sources
from photree.collection.store.collection_discovery import is_collection
from photree.common.fs import partition_subdirectories
from photree.foundation.layout import ALBUMS_DIR, COLLECTIONS_DIR, GPS_TRACKS_DIR
from photree.foundation.naming import NamingIssue, check_portable_dir_name
from photree.gps_track.store.discovery import is_gps_track

_IS_CONTENT: tuple[tuple[str, Callable[[Path], bool]], ...] = (
    (ALBUMS_DIR, has_media_sources),
    (COLLECTIONS_DIR, is_collection),
    (GPS_TRACKS_DIR, is_gps_track),
)
"""Each directory of a gallery that holds content, and what tells that content."""


@dataclass(frozen=True)
class BadFolderName:
    """A folder whose name some filesystems refuse, and why."""

    folder: Path
    issues: tuple[NamingIssue, ...]


def find_bad_folder_names(gallery_dir: Path) -> tuple[BadFolderName, ...]:
    """
    Return the folders above the albums, collections and GPS tracks to rename.

    photree files content by year, but reads it in any folder, so the user may
    have made one of any name. What the folders hold has checks of its own.
    """
    return tuple(
        BadFolderName(folder, issues)
        for name, is_content in _IS_CONTENT
        for folder in partition_subdirectories(gallery_dir / name, is_content)[1]
        if (issues := check_portable_dir_name(folder.name))
    )
