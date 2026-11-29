"""
Scan the gallery's albums and collections for a collection refresh.

Phase 1 of the refresh: every album and collection name is light-checked
and every metadata file read up front, so a refresh that will fail reports every
problem at once and modifies nothing.
"""

from dataclasses import dataclass
from pathlib import Path

from photree.album.naming import (
    ParsedAlbumName,
    check_album_naming,
    check_batch_date_collisions,
    parse_album_name,
)
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.hidden_names import find_stranded_albums
from photree.album.store.metadata import load_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.collection.naming import check_collection_naming
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.hidden_names import find_stranded_collection_moves
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import CollectionMetadata
from photree.foundation.layout import COLLECTIONS_DIR
from photree.foundation.metadata_io import read_or_none


@dataclass(frozen=True)
class AlbumInfo:
    """Parsed album info needed for collection refresh."""

    path: Path
    album_id: str
    parsed: ParsedAlbumName


@dataclass(frozen=True)
class ExistingCollection:
    """A collection found on disk, with its directory, metadata and folder name."""

    path: Path
    metadata: CollectionMetadata
    name: str


@dataclass(frozen=True)
class GalleryScan:
    """The gallery's albums and collections, and the errors found reading them."""

    albums: tuple[AlbumInfo, ...]
    collections: tuple[ExistingCollection, ...]
    errors: tuple[CollectionRefreshError, ...]


def _try_scan_album(album_dir: Path) -> AlbumInfo | CollectionRefreshError:
    """Validate and scan a single album. Returns info or error."""
    issues = check_album_naming(album_dir.name)
    parsed = parse_album_name(album_dir.name)
    meta = read_or_none(load_album_metadata, album_dir)
    match (issues, parsed, meta):
        case ((), ParsedAlbumName() as valid, AlbumMetadata() as valid_meta):
            return AlbumInfo(path=album_dir, album_id=valid_meta.id, parsed=valid)
        case ((), ParsedAlbumName(), None):
            return CollectionRefreshError(
                CollectionRefreshErrorKind.ALBUM_MISSING_METADATA,
                path=album_dir,
            )
        case _:
            return CollectionRefreshError(
                CollectionRefreshErrorKind.ALBUM_NAMING,
                path=album_dir,
                naming_issues=issues,
            )


def _try_scan_collection(col_dir: Path) -> ExistingCollection | CollectionRefreshError:
    issues = check_collection_naming(col_dir.name)
    meta = read_or_none(load_collection_metadata, col_dir)
    match (issues, meta):
        case ((), CollectionMetadata() as valid_meta):
            return ExistingCollection(
                path=col_dir,
                metadata=valid_meta,
                name=col_dir.name,
            )
        case ((), None):
            return CollectionRefreshError(
                CollectionRefreshErrorKind.COLLECTION_UNREADABLE_METADATA,
                path=col_dir,
            )
        case _:
            return CollectionRefreshError(
                CollectionRefreshErrorKind.COLLECTION_NAMING,
                path=col_dir,
                naming_issues=issues,
            )


def scan_existing_collections(
    gallery_dir: Path,
) -> tuple[tuple[ExistingCollection, ...], tuple[CollectionRefreshError, ...]]:
    """
    Read every collection under the gallery's collections directory.

    Return the collections that were read, then one error for each one whose
    name breaks the convention or whose metadata is missing or unreadable.
    """
    results = [
        _try_scan_collection(d)
        for d in discover_collections(gallery_dir / COLLECTIONS_DIR)
    ]
    return (
        tuple(r for r in results if isinstance(r, ExistingCollection)),
        tuple(r for r in results if isinstance(r, CollectionRefreshError)),
    )


def _stranded_move_errors(gallery_dir: Path) -> tuple[CollectionRefreshError, ...]:
    """
    Report each collection an earlier run left in the staging area.

    A refresh moves each collection it renames through
    ``.photree/staging/moving/<id>/<name>``, which discovery never enters, so
    such a collection is invisible: planning without it would mint a new ID
    for its series and orphan every reference to the old one. Its name says
    where it belongs.
    """
    return tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.STRANDED_COLLECTION_MOVE,
            path=stranded.path,
            target=stranded.target,
        )
        for stranded in find_stranded_collection_moves(gallery_dir)
    )


def _stranded_album_errors(gallery_dir: Path) -> tuple[CollectionRefreshError, ...]:
    """
    Report each album an interrupted reimport or rename left in the staging area.

    Discovery skips it, so planning without it would drop it from its
    collections, deleting an implicit one it alone backs, and the refresh
    after it is renamed back would recreate that collection with a new ID.
    """
    return tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.STRANDED_ALBUM,
            path=stranded.path,
            stranded_album=stranded,
        )
        for stranded in find_stranded_albums(gallery_dir)
    )


def _date_collision_errors(
    albums: tuple[AlbumInfo, ...],
) -> tuple[CollectionRefreshError, ...]:
    batch = check_batch_date_collisions([(a.path.name, a.parsed) for a in albums])
    return tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.DATE_COLLISION,
            name=album_date,
            album_names=names,
        )
        for album_date, names in batch.date_collisions
    )


def scan_gallery(gallery_dir: Path) -> GalleryScan:
    """
    Scan albums and collections; collect every reason to stop.

    Collisions are only checked once every name parses, since an
    unparseable name has no date to collide on.
    """
    album_results = [_try_scan_album(d) for d in discover_gallery_albums(gallery_dir)]
    albums = tuple(r for r in album_results if isinstance(r, AlbumInfo))
    album_errors = tuple(
        r for r in album_results if isinstance(r, CollectionRefreshError)
    )
    collections, collection_errors = scan_existing_collections(gallery_dir)
    return GalleryScan(
        albums=albums,
        collections=collections,
        errors=(
            *album_errors,
            *collection_errors,
            *_stranded_move_errors(gallery_dir),
            *_stranded_album_errors(gallery_dir),
            *(() if album_errors else _date_collision_errors(albums)),
        ),
    )
