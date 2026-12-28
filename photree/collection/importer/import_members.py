"""Import a collection's selection into its metadata as resolved members."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum, auto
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
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionKind,
    CollectionMetadata,
    MemberId,
    ThemeFilter,
)
from photree.common.exif import ExifTagReader
from photree.common.filechanges import delete_path, remove_empty_dir
from photree.common.kebab import kebab
from photree.foundation.ids import CollectionId


class CollectionImportErrorKind(StrEnum):
    """Why a collection cannot be imported into at all."""

    NO_METADATA = auto()
    NO_KIND = auto()
    COMPUTED_MEMBERS = auto()
    FILTERED_THEME = auto()  # *theme_filter*: what it looks for
    NO_SELECTION = auto()


class CollectionImportError(Exception):
    """
    The collection cannot be imported into.

    Structured (kind + path) so the CLI renders the message with
    ``relative_path`` and a suggestion; see
    :func:`photree.collection.importer.output.format_import_error`.
    """

    def __init__(
        self,
        kind: CollectionImportErrorKind,
        collection_dir: Path,
        *,
        theme_filter: ThemeFilter | None = None,
    ) -> None:
        """Build the error from why the import is refused and the collection's path."""
        self.kind = kind
        self.collection_dir = collection_dir
        self.theme_filter = theme_filter
        super().__init__(f"{kebab(kind)}: {collection_dir}")


@dataclass(frozen=True)
class CollectionImportResult:
    """The outcome of importing one collection's selection, written or not."""

    collection_dir: Path
    collection_id: CollectionId
    members: ResolvedMembers
    errors: tuple[ResolutionError, ...]
    warnings: tuple[ResolutionWarning, ...] = ()
    selection_errors: tuple[SelectionError, ...] = ()
    # Resolved entries the collection must not hold.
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


def _merge_ids[I: MemberId](existing: list[I], new: tuple[I, ...]) -> list[I]:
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
                delete_path(f)
        if not any(selection_dir.iterdir()):
            remove_empty_dir(selection_dir)

    csv_path = collection_dir / SELECTION_CSV
    if csv_path.is_file():
        delete_path(csv_path)


def _load_importable(
    collection_dir: Path,
) -> tuple[CollectionMetadata, CollectionKind]:
    """
    Load the collection's metadata and kind, refusing one that has none.

    And an era, or a theme with a filter: a refresh works out what they hold.
    """
    match (
        load_collection_metadata(collection_dir),
        find_collection_kind(collection_dir.resolve()),
    ):
        case (None, _):
            raise CollectionImportError(
                CollectionImportErrorKind.NO_METADATA,
                collection_dir,
            )
        case (_, None):
            raise CollectionImportError(
                CollectionImportErrorKind.NO_KIND,
                collection_dir,
            )
        case (_, CollectionKind.ERA):
            raise CollectionImportError(
                CollectionImportErrorKind.COMPUTED_MEMBERS,
                collection_dir,
            )
        case (
            CollectionMetadata(filter=ThemeFilter() as theme_filter),
            CollectionKind.THEME,
        ):
            raise CollectionImportError(
                CollectionImportErrorKind.FILTERED_THEME,
                collection_dir,
                theme_filter=theme_filter,
            )
        case (metadata, kind):
            return metadata, kind


def _merged_metadata(
    metadata: CollectionMetadata,
    members: ResolvedMembers,
) -> CollectionMetadata:
    return metadata.model_copy(
        update={
            "albums": _merge_ids(metadata.albums, members.albums),
            "collections": _merge_ids(metadata.collections, members.collections),
            "images": _merge_ids(metadata.images, members.images),
            "videos": _merge_ids(metadata.videos, members.videos),
        },
    )


@dataclass(frozen=True)
class CollectionImportPlan:
    """
    What importing a collection's selection does, resolved before anything is written.

    *merged* is the metadata the import saves, ``None`` when the import
    fails and writes nothing; *result* is what the import reports.
    """

    result: CollectionImportResult
    merged: CollectionMetadata | None = None


def plan_collection_import(
    collection_dir: Path,
    gallery_index: Callable[[], GalleryIndex],
    *,
    exiftool: ExifTagReader | None = None,
) -> CollectionImportPlan:
    """
    Resolve selection entries against the gallery, writing nothing.

    *gallery_index* returns the gallery to resolve against. It is called
    only once the collection and its selection are known to be usable, so a
    collection that cannot be imported into fails without a gallery scan.
    Unusable selection rows (e.g. an unparseable date) fail the import
    before anything is resolved, and so does a resolved member the
    collection must not hold (see :mod:`.member_rules`).

    Raises :class:`CollectionImportError` when the collection has no
    metadata, is in no kind's directory, is an era or a theme with a filter, or
    has no selection entries.
    """
    metadata, kind = _load_importable(collection_dir)

    sources = read_selection(collection_dir, exiftool=exiftool)
    if sources.errors:
        return CollectionImportPlan(
            CollectionImportResult(
                collection_dir,
                metadata.id,
                _EMPTY_MEMBERS,
                errors=(),
                selection_errors=sources.errors,
            ),
        )
    if not sources.merged:
        raise CollectionImportError(
            CollectionImportErrorKind.NO_SELECTION,
            collection_dir,
        )

    index = gallery_index()
    resolution = resolve_entries(sources.merged, index)
    member_errors = check_member_rules(
        metadata.id,
        kind,
        resolution.resolved,
        index,
        private=parse_collection_name(collection_dir.resolve().name).private,
    )
    return CollectionImportPlan(
        result=CollectionImportResult(
            collection_dir=collection_dir,
            collection_id=metadata.id,
            members=resolution.members,
            errors=resolution.errors,
            warnings=resolution.warnings,
            member_errors=member_errors,
            unreadable_albums=index.unreadable_albums,
            unreadable_collections=index.unreadable_collections,
        ),
        merged=(
            _merged_metadata(metadata, resolution.members)
            if resolution.success and not member_errors
            else None
        ),
    )


def carry_out_collection_import(plan: CollectionImportPlan) -> CollectionImportResult:
    """
    Save the merged metadata of *plan* and clean up the selection sources.

    A plan whose import fails writes nothing.
    """
    if plan.merged is not None:
        save_collection_metadata(plan.result.collection_dir, plan.merged)
        _cleanup_selection(plan.result.collection_dir)
    return plan.result


def import_collection_members(
    collection_dir: Path,
    gallery_index: Callable[[], GalleryIndex],
    *,
    exiftool: ExifTagReader | None = None,
) -> CollectionImportResult:
    """
    Resolve selection entries and merge into collection metadata.

    Plans the import (:func:`plan_collection_import`, which raises its
    refusals), then carries the plan out: on success, saves the updated
    metadata and cleans up the selection sources.
    """
    return carry_out_collection_import(
        plan_collection_import(collection_dir, gallery_index, exiftool=exiftool),
    )
