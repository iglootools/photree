"""Indexing albums by the ID in their ``.photree/album.yaml``."""

import itertools
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from photree.album.store.metadata import load_album_metadata
from photree.foundation.ids import AlbumId


@dataclass(frozen=True)
class AlbumIndex:
    """Album paths by album ID, with the IDs that several albums share."""

    id_to_path: Mapping[AlbumId, Path]
    """Internal UUID → album path (first occurrence when duplicates exist)."""

    duplicates: Mapping[AlbumId, tuple[Path, ...]]
    """IDs that map to more than one album path."""


class MissingAlbumIdError(Exception):
    """
    Raised when discovered albums lack a ``.photree/album.yaml`` ID.

    A plain class rather than a frozen dataclass: raising assigns
    ``__traceback__``, which a frozen dataclass forbids.
    """

    def __init__(self, albums: tuple[Path, ...]) -> None:
        """Build the error from the albums that have no ID."""
        self.albums = albums
        super().__init__(f"{len(albums)} album(s) without an ID")


def build_album_index(albums: list[Path]) -> AlbumIndex:
    """
    Build an ID→path index from a list of album paths.

    Raises :class:`MissingAlbumIdError` if any album lacks an ID.
    """
    loaded = [(album_dir, load_album_metadata(album_dir)) for album_dir in albums]
    missing = tuple(album_dir for album_dir, meta in loaded if meta is None)
    if missing:
        raise MissingAlbumIdError(albums=missing)

    pairs = [(meta.id, album_dir) for album_dir, meta in loaded if meta is not None]

    sorted_pairs = sorted(pairs, key=lambda t: t[0])
    grouped = {
        aid: tuple(p for _, p in group)
        for aid, group in itertools.groupby(sorted_pairs, key=lambda t: t[0])
    }

    return AlbumIndex(
        id_to_path={aid: paths[0] for aid, paths in grouped.items()},
        duplicates={aid: paths for aid, paths in grouped.items() if len(paths) > 1},
    )


def find_duplicate_album_ids(
    albums: list[Path],
) -> dict[AlbumId, list[Path]]:
    """
    Find albums that share the same ID.

    Returns a dict mapping each duplicated album ID to the list of paths
    that share it. Albums without metadata are silently skipped.
    """
    pairs = [
        (meta.id, album_dir)
        for album_dir in albums
        if (meta := load_album_metadata(album_dir)) is not None
    ]
    sorted_pairs = sorted(pairs, key=lambda t: t[0])
    grouped = {
        aid: [p for _, p in group]
        for aid, group in itertools.groupby(sorted_pairs, key=lambda t: t[0])
    }
    return {aid: paths for aid, paths in grouped.items() if len(paths) > 1}


class AlbumIdNotFoundError(KeyError):
    """An album ID is absent from the gallery index (``album_id`` attribute)."""

    def __init__(self, album_id: AlbumId) -> None:
        """Build the error from the album ID that was not found."""
        self.album_id = album_id
        super().__init__(f"Album ID not found in gallery index: {album_id}")


def resolve_album_path_by_id(index: Mapping[AlbumId, Path], album_id: AlbumId) -> Path:
    """
    Look up an album path by internal UUID.

    Raises :class:`AlbumIdNotFoundError` (a :class:`KeyError`) when *album_id*
    is not in the index.
    """
    try:
        return index[album_id]
    except KeyError:
        raise AlbumIdNotFoundError(album_id) from None
