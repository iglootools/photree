"""The schema of a collection's ``.photree/collection.yaml`` and its enums."""

from enum import StrEnum

from pydantic import Field

from photree.foundation.model import PhotreeModel

COLLECTION_YAML = "collection.yaml"


class MemberType(StrEnum):
    """Kind of a collection member: which of the member lists holds it."""

    ALBUM = "album"
    COLLECTION = "collection"
    IMAGE = "image"
    VIDEO = "video"


class CollectionMembers(StrEnum):
    """How members are selected."""

    SMART = "smart"
    MANUAL = "manual"


class CollectionLifecycle(StrEnum):
    """How the collection is managed."""

    IMPLICIT = "implicit"
    EXPLICIT = "explicit"


class CollectionStrategy(StrEnum):
    """Rule for member selection."""

    IMPORT = "import"
    DATE_RANGE = "date-range"
    ALBUM_SERIES = "album-series"
    CHAPTER = "chapter"


_VALID_COMBINATIONS: set[
    tuple[CollectionMembers, CollectionLifecycle, CollectionStrategy]
] = {
    (CollectionMembers.MANUAL, CollectionLifecycle.EXPLICIT, CollectionStrategy.IMPORT),
    (
        CollectionMembers.SMART,
        CollectionLifecycle.EXPLICIT,
        CollectionStrategy.DATE_RANGE,
    ),
    (CollectionMembers.SMART, CollectionLifecycle.EXPLICIT, CollectionStrategy.CHAPTER),
    (
        CollectionMembers.SMART,
        CollectionLifecycle.IMPLICIT,
        CollectionStrategy.ALBUM_SERIES,
    ),
}


def is_valid_collection_config(
    members: CollectionMembers,
    lifecycle: CollectionLifecycle,
    strategy: CollectionStrategy,
) -> bool:
    """Tell whether the members/lifecycle/strategy combination is allowed."""
    return (members, lifecycle, strategy) in _VALID_COMBINATIONS


def default_members(lifecycle: CollectionLifecycle) -> CollectionMembers:
    """
    Return the members a collection converted to *lifecycle* takes by default.

    Smart for an implicit collection, its only valid members; manual for an
    explicit one, which keeps the members an implicit collection had as a
    list the user then owns.
    """
    match lifecycle:
        case CollectionLifecycle.IMPLICIT:
            return CollectionMembers.SMART
        case CollectionLifecycle.EXPLICIT:
            return CollectionMembers.MANUAL


def default_strategy(
    members: CollectionMembers,
    lifecycle: CollectionLifecycle,
) -> CollectionStrategy:
    """
    Return the strategy a collection takes when none is asked for.

    The one valid combination for an implicit collection (album-series),
    date-range for a smart explicit one (chapter has to be asked for), and
    import for a manual one.
    """
    match (members, lifecycle):
        case (_, CollectionLifecycle.IMPLICIT):
            return CollectionStrategy.ALBUM_SERIES
        case (CollectionMembers.SMART, CollectionLifecycle.EXPLICIT):
            return CollectionStrategy.DATE_RANGE
        case (CollectionMembers.MANUAL, CollectionLifecycle.EXPLICIT):
            return CollectionStrategy.IMPORT


class CollectionMetadata(PhotreeModel):
    """Per-collection metadata stored in ``.photree/collection.yaml``."""

    id: str = Field(description="UUID v7 identifying the collection.")
    members: CollectionMembers = Field(description="How members are selected.")
    lifecycle: CollectionLifecycle = Field(description="How the collection is managed.")
    strategy: CollectionStrategy = Field(
        default=CollectionStrategy.IMPORT,
        description="Rule for member selection.",
    )
    albums: list[str] = Field(default_factory=list, description="Album internal UUIDs.")
    collections: list[str] = Field(
        default_factory=list,
        description="Collection internal UUIDs.",
    )
    images: list[str] = Field(default_factory=list, description="Image internal UUIDs.")
    videos: list[str] = Field(default_factory=list, description="Video internal UUIDs.")
    restoring_series: bool = Field(
        default=False,
        # Written only while true, so the collections that never need it keep
        # the file they had.
        exclude_if=lambda restoring: not restoring,
        description=(
            "Set by 'gallery refresh' while it adds this implicit collection's "
            "title back to its members' names, and cleared once every member "
            "carries it: a refresh interrupted part-way resumes the restore "
            "instead of reading the members not yet renamed as taken out of "
            "the series."
        ),
    )
