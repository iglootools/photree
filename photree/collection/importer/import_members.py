"""Import a collection's selection into its metadata as resolved members."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.collection.importer.member_rules import (
    MemberRuleError,
    check_member_rules,
)
from photree.collection.importer.resolve import (
    GalleryIndex,
    ResolutionError,
    ResolutionWarning,
    ResolvedMembers,
    resolve_entries,
)
from photree.collection.importer.selection import (
    SELECTION_CSV,
    SELECTION_DIR,
    SelectionError,
    read_selection,
)
from photree.collection.naming import parse_collection_name
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
)
from photree.common.exif import ExifTagReader


class CollectionImportErrorKind(StrEnum):
    """Why a collection cannot be imported into at all."""

    NO_METADATA = "no-metadata"
    IMPLICIT_COLLECTION = "implicit-collection"
    SMART_COLLECTION = "smart-collection"
    NO_SELECTION = "no-selection"


class CollectionImportError(Exception):
    """
    The collection cannot be imported into.

    Structured (kind + path) so the CLI renders the message with
    ``display_path`` and a suggestion; see
    :func:`photree.collection.importer.output.format_import_error`.
    """

    def __init__(self, kind: CollectionImportErrorKind, collection_dir: Path) -> None:
        """Build the error from why the import is refused and the collection's path."""
        self.kind = kind
        self.collection_dir = collection_dir
        super().__init__(f"{kind}: {collection_dir}")


@dataclass(frozen=True)
class CollectionImportResult:
    """The outcome of importing one collection's selection, written or not."""

    collection_dir: Path
    collection_id: str
    members: ResolvedMembers
    errors: tuple[ResolutionError, ...]
    warnings: tuple[ResolutionWarning, ...] = ()
    selection_errors: tuple[SelectionError, ...] = ()
    # Resolved entries the collection must not hold (private, cycle).
    member_errors: tuple[MemberRuleError, ...] = ()
    # The gallery's albums and collections that could not be read while
    # resolving (see GalleryIndex): entries they hold may be not found.
    unreadable_albums: tuple[Path, ...] = ()
    unreadable_collections: tuple[Path, ...] = ()

    @property
    def success(self) -> bool:
        """Whether every row was read and every entry resolved to an allowed member."""
        return not self.errors and not self.selection_errors and not self.member_errors


_EMPTY_MEMBERS = ResolvedMembers(albums=(), collections=(), images=(), videos=())


def _merge_ids(existing: list[str], new: tuple[str, ...]) -> list[str]:
    """Merge new IDs into existing list, preserving order and avoiding duplicates."""
    seen = set(existing)
    return [
        *existing,
        *(item for item in new if item not in seen),
    ]


def _cleanup_selection(collection_dir: Path) -> None:
    """Remove selection sources after successful import."""
    selection_dir = collection_dir / SELECTION_DIR
    if selection_dir.is_dir():
        for f in selection_dir.iterdir():
            if f.is_file():
                f.unlink()
        if not any(selection_dir.iterdir()):
            selection_dir.rmdir()

    csv_path = collection_dir / SELECTION_CSV
    if csv_path.is_file():
        csv_path.unlink()


def _load_importable(collection_dir: Path) -> CollectionMetadata:
    """Load the collection's metadata, refusing collections that cannot import."""
    metadata = load_collection_metadata(collection_dir)
    match metadata:
        case None:
            raise CollectionImportError(
                CollectionImportErrorKind.NO_METADATA,
                collection_dir,
            )
        case CollectionMetadata(lifecycle=CollectionLifecycle.IMPLICIT):
            raise CollectionImportError(
                CollectionImportErrorKind.IMPLICIT_COLLECTION,
                collection_dir,
            )
        case CollectionMetadata(members=CollectionMembers.SMART):
            raise CollectionImportError(
                CollectionImportErrorKind.SMART_COLLECTION,
                collection_dir,
            )
        case _:
            return metadata


def _merged_metadata(
    metadata: CollectionMetadata,
    members: ResolvedMembers,
) -> CollectionMetadata:
    return CollectionMetadata(
        id=metadata.id,
        members=metadata.members,
        lifecycle=metadata.lifecycle,
        strategy=metadata.strategy,
        albums=_merge_ids(metadata.albums, members.albums),
        collections=_merge_ids(metadata.collections, members.collections),
        images=_merge_ids(metadata.images, members.images),
        videos=_merge_ids(metadata.videos, members.videos),
    )


def import_collection_members(
    collection_dir: Path,
    gallery_index: Callable[[], GalleryIndex],
    *,
    dry_run: bool = False,
    exiftool: ExifTagReader | None = None,
) -> CollectionImportResult:
    """
    Resolve selection entries and merge into collection metadata.

    *gallery_index* returns the gallery to resolve against. It is called
    only once the collection and its selection are known to be usable, so a
    collection that cannot be imported into fails without a gallery scan.
    Returns the result with resolved members or errors. On success (and
    not dry_run), saves updated metadata and cleans up selection sources.
    Unusable selection rows (e.g. an unparseable date) fail the import
    before anything is resolved or written, and so does a resolved member
    the collection must not hold (see :mod:`.member_rules`): a private one in
    a non-private collection, or one that contains the collection back.

    Raises :class:`CollectionImportError` when the collection has no
    metadata, cannot be imported into (implicit/smart), or has no
    selection entries.
    """
    metadata = _load_importable(collection_dir)

    sources = read_selection(collection_dir, exiftool=exiftool)
    if sources.errors:
        return CollectionImportResult(
            collection_dir,
            metadata.id,
            _EMPTY_MEMBERS,
            errors=(),
            selection_errors=sources.errors,
        )
    if not sources.merged:
        raise CollectionImportError(
            CollectionImportErrorKind.NO_SELECTION,
            collection_dir,
        )

    index = gallery_index()
    result = resolve_entries(sources.merged, index)
    member_errors = check_member_rules(
        metadata.id,
        result.resolved,
        index,
        private=parse_collection_name(collection_dir.name).private,
    )
    if result.success and not member_errors and not dry_run:
        save_collection_metadata(
            collection_dir,
            _merged_metadata(metadata, result.members),
        )
        _cleanup_selection(collection_dir)

    return CollectionImportResult(
        collection_dir=collection_dir,
        collection_id=metadata.id,
        members=result.members,
        errors=result.errors,
        warnings=result.warnings,
        member_errors=member_errors,
        unreadable_albums=index.unreadable_albums,
        unreadable_collections=index.unreadable_collections,
    )
