"""The schema of a collection's ``.photree/collection.yaml`` and its enums."""

from enum import StrEnum, auto
from typing import Annotated

from pydantic import Field

from photree.foundation.ids import AlbumId, CollectionId, MediaId
from photree.foundation.model import KebabValue, PhotreeModel

COLLECTION_YAML = "collection.yaml"


class MemberType(StrEnum):
    """Kind of a collection member: which of the member lists holds it."""

    ALBUM = auto()
    COLLECTION = auto()
    IMAGE = auto()
    VIDEO = auto()


type MemberId = AlbumId | CollectionId | MediaId
"""The internal ID of a collection member, of the kind its :class:`MemberType` says."""


class CollectionMembers(StrEnum):
    """How members are selected."""

    SMART = auto()
    MANUAL = auto()


class CollectionLifecycle(StrEnum):
    """How the collection is managed."""

    IMPLICIT = auto()
    EXPLICIT = auto()


class CollectionStrategy(StrEnum):
    """Rule for member selection."""

    IMPORT = auto()
    DATE_RANGE = auto()
    ALBUM_SERIES = auto()
    CHAPTER = auto()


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

    id: CollectionId = Field(description="UUID v7 identifying the collection.")
    members: CollectionMembers = Field(description="How members are selected.")
    lifecycle: CollectionLifecycle = Field(description="How the collection is managed.")
    strategy: Annotated[CollectionStrategy, KebabValue()] = Field(
        default=CollectionStrategy.IMPORT,
        description="Rule for member selection.",
    )
    albums: list[AlbumId] = Field(
        default_factory=list,
        description="Album internal UUIDs.",
    )
    collections: list[CollectionId] = Field(
        default_factory=list,
        description="Collection internal UUIDs.",
    )
    images: list[MediaId] = Field(
        default_factory=list,
        description="Image internal UUIDs.",
    )
    videos: list[MediaId] = Field(
        default_factory=list,
        description="Video internal UUIDs.",
    )
