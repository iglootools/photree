"""Collection initialization — create ``.photree/collection.yaml``."""

from collections.abc import Callable
from pathlib import Path

from photree.album.naming import NamingIssue
from photree.collection.id import generate_collection_id
from photree.collection.naming import check_collection_naming
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
)
from photree.foundation.ids import CollectionId
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules


class CollectionAlreadyInitializedError(Exception):
    """The collection already has metadata; its ID must not be replaced."""

    def __init__(self, collection_dir: Path, existing_id: CollectionId) -> None:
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


def plan_collection_init(
    collection_dir: Path,
    *,
    members: CollectionMembers,
    lifecycle: CollectionLifecycle,
    strategy: CollectionStrategy,
    name_rules: NameRules = NO_REPLACEMENTS,
    new_id: Callable[[], CollectionId] = generate_collection_id,
) -> CollectionMetadata:
    """
    Return the fresh metadata initializing *collection_dir* writes, writing nothing.

    Raises :class:`InvalidCollectionNameError` when the folder name breaks
    the naming convention, since every command reading the collection would
    then misread its date, title or private tag. Raises
    :class:`CollectionAlreadyInitializedError` when metadata exists,
    and :class:`~photree.foundation.metadata_io.InvalidMetadataError` when it exists but
    is corrupt: overwriting either would mint a new ID and orphan every
    reference to the old one.
    """
    issues = check_collection_naming(collection_dir.resolve().name, name_rules)
    if issues:
        raise InvalidCollectionNameError(collection_dir, issues)
    existing = load_collection_metadata(collection_dir)
    if existing is not None:
        raise CollectionAlreadyInitializedError(collection_dir, existing.id)
    return CollectionMetadata(
        id=new_id(),
        members=members,
        lifecycle=lifecycle,
        strategy=strategy,
    )


def init_collection(
    collection_dir: Path,
    *,
    members: CollectionMembers,
    lifecycle: CollectionLifecycle,
    strategy: CollectionStrategy,
    name_rules: NameRules = NO_REPLACEMENTS,
    new_id: Callable[[], CollectionId] = generate_collection_id,
) -> CollectionMetadata:
    """
    Write fresh metadata for *collection_dir* and return it.

    Raises as :func:`plan_collection_init` does.
    """
    metadata = plan_collection_init(
        collection_dir,
        members=members,
        lifecycle=lifecycle,
        strategy=strategy,
        name_rules=name_rules,
        new_id=new_id,
    )
    save_collection_metadata(collection_dir, metadata)
    return metadata
