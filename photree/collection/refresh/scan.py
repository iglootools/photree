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
    find_lone_series,
    parse_album_name,
)
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.curated import (
    AlbumKind,
    CuratedMetadata,
    load_curated_metadata,
)
from photree.album.store.metadata import load_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.collection.naming import check_collection_naming
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind, find_theme_category
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import CollectionKind, CollectionMetadata
from photree.foundation.gallery_metadata import resolve_name_rules
from photree.foundation.ids import AlbumId
from photree.foundation.layout import COLLECTIONS_DIR
from photree.foundation.metadata_io import read_or_none
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules


@dataclass(frozen=True)
class AlbumInfo:
    """Parsed album info needed for collection refresh."""

    path: Path
    album_id: AlbumId
    parsed: ParsedAlbumName
    kind: AlbumKind = AlbumKind.EVENT


@dataclass(frozen=True)
class ExistingCollection:
    """A collection found on disk: its directory, kind, metadata and name."""

    path: Path
    kind: CollectionKind
    metadata: CollectionMetadata
    name: str


@dataclass(frozen=True)
class GalleryScan:
    """The gallery's albums and collections, and the errors found reading them."""

    albums: tuple[AlbumInfo, ...]
    collections: tuple[ExistingCollection, ...]
    errors: tuple[CollectionRefreshError, ...]


def _try_scan_album(
    album_dir: Path,
    rules: NameRules,
) -> AlbumInfo | CollectionRefreshError:
    """Validate and scan a single album. Returns info or error."""
    issues = check_album_naming(album_dir.name, rules)
    parsed = parse_album_name(album_dir.name)
    meta = read_or_none(load_album_metadata, album_dir)
    curated = read_or_none(load_curated_metadata, album_dir)
    match (issues, parsed, meta, curated):
        case (
            (),
            ParsedAlbumName() as valid,
            AlbumMetadata() as valid_meta,
            CuratedMetadata() as valid_curated,
        ):
            return AlbumInfo(
                path=album_dir,
                album_id=valid_meta.id,
                parsed=valid,
                kind=valid_curated.kind or AlbumKind.EVENT,
            )
        case ((), ParsedAlbumName(), AlbumMetadata(), None):
            # Read as an event, it would be given one the user may not want.
            return CollectionRefreshError(
                CollectionRefreshErrorKind.ALBUM_UNREADABLE_CURATED,
                path=album_dir,
            )
        case ((), ParsedAlbumName(), None, _):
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


def _try_scan_collection(
    col_dir: Path,
    rules: NameRules,
) -> ExistingCollection | CollectionRefreshError:
    kind = find_collection_kind(col_dir)
    issues = check_collection_naming(
        col_dir.name,
        rules,
        era=kind is CollectionKind.ERA,
    )
    meta = read_or_none(load_collection_metadata, col_dir)
    match (issues, kind, meta):
        case ((), CollectionKind.THEME, _) if find_theme_category(col_dir) is None:
            return CollectionRefreshError(
                CollectionRefreshErrorKind.THEME_WITHOUT_CATEGORY,
                path=col_dir,
            )
        case ((), CollectionKind() as valid_kind, CollectionMetadata() as valid_meta):
            return ExistingCollection(
                path=col_dir,
                kind=valid_kind,
                metadata=valid_meta,
                name=col_dir.name,
            )
        case ((), None, _):
            return CollectionRefreshError(
                CollectionRefreshErrorKind.COLLECTION_WITHOUT_KIND,
                path=col_dir,
            )
        case ((), _, None):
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
    rules: NameRules = NO_REPLACEMENTS,
) -> tuple[tuple[ExistingCollection, ...], tuple[CollectionRefreshError, ...]]:
    """
    Read every collection under the gallery's collections directory.

    Return the collections that were read, then one error for each one whose
    name breaks the convention, *rules* included, that is in no kind's or
    category's directory, or whose metadata is missing or unreadable.
    """
    results = [
        _try_scan_collection(d, rules)
        for d in discover_collections(gallery_dir / COLLECTIONS_DIR)
    ]
    return (
        tuple(r for r in results if isinstance(r, ExistingCollection)),
        tuple(r for r in results if isinstance(r, CollectionRefreshError)),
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


def _lone_series_errors(
    albums: tuple[AlbumInfo, ...],
) -> tuple[CollectionRefreshError, ...]:
    alone = set(find_lone_series([(a.path.name, a.parsed) for a in albums]))
    return tuple(
        CollectionRefreshError(CollectionRefreshErrorKind.LONE_SERIES, path=a.path)
        for a in albums
        if a.path.name in alone
    )


def scan_gallery(gallery_dir: Path) -> GalleryScan:
    """
    Scan albums and collections; collect every reason to stop.

    Names are checked against the gallery's own rules too.
    What compares the names with each other, collisions and series, is only
    checked once every name parses: an unparseable one has no date or series.
    """
    rules = resolve_name_rules(gallery_dir)
    album_results = [
        _try_scan_album(d, rules) for d in discover_gallery_albums(gallery_dir)
    ]
    albums = tuple(r for r in album_results if isinstance(r, AlbumInfo))
    album_errors = tuple(
        r for r in album_results if isinstance(r, CollectionRefreshError)
    )
    collections, collection_errors = scan_existing_collections(gallery_dir, rules)
    return GalleryScan(
        albums=albums,
        collections=collections,
        errors=(
            *album_errors,
            *collection_errors,
            *(
                ()
                if album_errors
                else (*_date_collision_errors(albums), *_lone_series_errors(albums))
            ),
        ),
    )
