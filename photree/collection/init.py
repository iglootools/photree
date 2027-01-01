"""Collection initialization — create ``.photree/collection.yaml``."""

from collections.abc import Callable
from pathlib import Path

from photree.collection.id import generate_collection_id
from photree.collection.naming import check_collection_naming
from photree.collection.settings import (
    NO_SETTINGS,
    GivenSettings,
    with_settings,
)
from photree.collection.store.collection_discovery import is_collection
from photree.collection.store.kind import find_collection_kind, find_theme_category
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionKind, CollectionMetadata
from photree.foundation.ids import CollectionId
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules
from photree.foundation.naming import NamingIssue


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


class CollectionWithoutKindError(ValueError):
    """The collection is in no kind's directory, so nothing says what it is."""

    def __init__(self, collection_dir: Path) -> None:
        """Build the error from the collection's directory."""
        self.collection_dir = collection_dir
        super().__init__(f"Not in the directory of a collection kind: {collection_dir}")


class ThemeInsideThemeError(ValueError):
    """The theme is inside another one, where no command would find it."""

    def __init__(self, theme_dir: Path, outer_dir: Path) -> None:
        """Build the error from both directories."""
        self.theme_dir = theme_dir
        self.outer_dir = outer_dir
        super().__init__(f"Inside another theme: {theme_dir}")


class ThemeWithoutCategoryError(ValueError):
    """The theme is in no category's directory, so nothing says where it is shown."""

    def __init__(self, theme_dir: Path) -> None:
        """Build the error from the theme's directory."""
        self.theme_dir = theme_dir
        super().__init__(f"Not in the directory of a theme category: {theme_dir}")


def plan_collection_init(
    collection_dir: Path,
    *,
    settings: GivenSettings = NO_SETTINGS,
    name_rules: NameRules = NO_REPLACEMENTS,
    new_id: Callable[[], CollectionId] = generate_collection_id,
) -> CollectionMetadata:
    """
    Return the fresh metadata initializing *collection_dir* writes, writing nothing.

    Raises :class:`InvalidCollectionNameError` when the folder name breaks
    the naming convention, since every command reading the collection would
    then misread its date, title or private tag, and
    :class:`CollectionWithoutKindError` when it is in no kind's directory, or
    :class:`ThemeWithoutCategoryError` when it is a theme in no category's, or
    :class:`ThemeInsideThemeError` when it is in another theme's.
    Raises :class:`~photree.collection.settings.SettingsError` when *settings*
    do not make a collection of its kind, such as an era without any. Raises
    :class:`CollectionAlreadyInitializedError` when metadata exists,
    and :class:`~photree.foundation.metadata_io.InvalidMetadataError` when it exists but
    is corrupt: overwriting either would mint a new ID and orphan every
    reference to the old one.
    """
    kind = find_collection_kind(collection_dir.resolve())
    issues = check_collection_naming(
        collection_dir.resolve().name,
        name_rules,
        era=kind is CollectionKind.ERA,
    )
    if issues:
        raise InvalidCollectionNameError(collection_dir, issues)
    if kind is None:
        raise CollectionWithoutKindError(collection_dir)
    if (
        kind is CollectionKind.THEME
        and find_theme_category(collection_dir.resolve()) is None
    ):
        raise ThemeWithoutCategoryError(collection_dir)
    if kind is CollectionKind.THEME:
        for outer_dir in collection_dir.resolve().parents:
            if is_collection(outer_dir):
                raise ThemeInsideThemeError(collection_dir, outer_dir)
    existing = load_collection_metadata(collection_dir)
    if existing is not None:
        raise CollectionAlreadyInitializedError(collection_dir, existing.id)
    return with_settings(CollectionMetadata(id=new_id()), kind, settings)


def init_collection(
    collection_dir: Path,
    *,
    settings: GivenSettings = NO_SETTINGS,
    name_rules: NameRules = NO_REPLACEMENTS,
    new_id: Callable[[], CollectionId] = generate_collection_id,
) -> CollectionMetadata:
    """
    Write fresh metadata for *collection_dir* and return it.

    Raises as :func:`plan_collection_init` does.
    """
    metadata = plan_collection_init(
        collection_dir,
        settings=settings,
        name_rules=name_rules,
        new_id=new_id,
    )
    save_collection_metadata(collection_dir, metadata)
    return metadata
