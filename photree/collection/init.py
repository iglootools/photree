"""Collection initialization — create ``.photree/collection.yaml``."""

from collections.abc import Callable
from pathlib import Path

from photree.album.naming import NamingIssue
from photree.collection.era_settings import EraSettings
from photree.collection.id import generate_collection_id
from photree.collection.naming import check_collection_naming
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionKind, CollectionMetadata
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules


class CollectionAlreadyInitializedError(Exception):
    """The collection already has metadata; its ID must not be replaced."""

    def __init__(self, collection_dir: Path, existing_id: str) -> None:
        """Build the error from the collection's directory and the ID it already has."""
        self.collection_dir = collection_dir
        self.existing_id = existing_id
        super().__init__(f"Collection already initialized: {collection_dir}")


class InvalidCollectionNameError(ValueError):
    """The collection's folder name breaks the naming convention."""

    def __init__(self, collection_dir: Path, issues: tuple[NamingIssue, ...]) -> None:
        """Build the error from the collection's directory and its naming issues."""
        self.collection_dir = collection_dir
        self.issues = issues
        super().__init__(f"Invalid collection name: {collection_dir.name}")


class CollectionWithoutKindError(ValueError):
    """The collection is in no kind's directory, so nothing says what it is."""

    def __init__(self, collection_dir: Path) -> None:
        """Build the error from the collection's directory."""
        self.collection_dir = collection_dir
        super().__init__(f"Not in the directory of a collection kind: {collection_dir}")


class EraSettingsMismatchError(ValueError):
    """An era was given no thread and periods, or another collection was given some."""

    def __init__(self, collection_dir: Path, kind: CollectionKind) -> None:
        """Build the error from the collection's directory and its kind."""
        self.collection_dir = collection_dir
        self.kind = kind
        super().__init__(f"Era settings do not fit a collection of kind {kind}")


def plan_collection_init(
    collection_dir: Path,
    *,
    era: EraSettings | None = None,
    name_rules: NameRules = NO_REPLACEMENTS,
    new_id: Callable[[], str] = generate_collection_id,
) -> CollectionMetadata:
    """
    Return the fresh metadata initializing *collection_dir* writes, writing nothing.

    Raises :class:`InvalidCollectionNameError` when the folder name breaks
    the naming convention, since every command reading the collection would
    then misread its date, title or private tag, and
    :class:`CollectionWithoutKindError` when it is in no kind's directory. *era*
    is for an era, which needs it: otherwise raises
    :class:`EraSettingsMismatchError`. Raises
    :class:`CollectionAlreadyInitializedError` when metadata exists,
    and :class:`~photree.foundation.metadata_io.InvalidMetadataError` when it exists but
    is corrupt: overwriting either would mint a new ID and orphan every
    reference to the old one.
    """
    issues = check_collection_naming(collection_dir.resolve().name, name_rules)
    if issues:
        raise InvalidCollectionNameError(collection_dir, issues)
    kind = find_collection_kind(collection_dir.resolve())
    if kind is None:
        raise CollectionWithoutKindError(collection_dir)
    if (kind is CollectionKind.ERA) != (era is not None):
        raise EraSettingsMismatchError(collection_dir, kind)
    existing = load_collection_metadata(collection_dir)
    if existing is not None:
        raise CollectionAlreadyInitializedError(collection_dir, existing.id)
    return CollectionMetadata(
        id=new_id(),
        thread=era.thread if era is not None else None,
        periods=list(era.periods) if era is not None else None,
    )


def init_collection(
    collection_dir: Path,
    *,
    era: EraSettings | None = None,
    name_rules: NameRules = NO_REPLACEMENTS,
    new_id: Callable[[], str] = generate_collection_id,
) -> CollectionMetadata:
    """
    Write fresh metadata for *collection_dir* and return it.

    Raises as :func:`plan_collection_init` does.
    """
    metadata = plan_collection_init(
        collection_dir,
        era=era,
        name_rules=name_rules,
        new_id=new_id,
    )
    save_collection_metadata(collection_dir, metadata)
    return metadata
