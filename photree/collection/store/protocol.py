"""The schema of a collection's ``.photree/collection.yaml``, and the kinds."""

from collections.abc import Mapping, Sequence
from enum import StrEnum, auto

from pydantic import Field

from photree.foundation.ids import AlbumId, CollectionId, MediaId
from photree.foundation.layout import EVENTS_DIR, SELECTIONS_DIR
from photree.foundation.model import PhotreeModel

COLLECTION_YAML = "collection.yaml"


class MemberType(StrEnum):
    """Kind of a collection member: which of the member lists holds it."""

    ALBUM = auto()
    COLLECTION = auto()
    IMAGE = auto()
    VIDEO = auto()


type MemberId = AlbumId | CollectionId | MediaId
"""The internal ID of a collection member, of the kind its :class:`MemberType` says."""


class CollectionKind(StrEnum):
    """What a collection is, set by the directory of ``collections/`` it is in."""

    EVENT = auto()
    """Something that happened: albums and smaller events, in no other event."""

    SELECTION = auto()
    """Photos and videos picked by hand."""


KIND_DIRS = {
    CollectionKind.EVENT: EVENTS_DIR,
    CollectionKind.SELECTION: SELECTIONS_DIR,
}
"""The directory of ``collections/`` that holds each kind."""

MEMBER_TYPES = {
    CollectionKind.EVENT: frozenset({MemberType.ALBUM, MemberType.COLLECTION}),
    CollectionKind.SELECTION: frozenset({MemberType.IMAGE, MemberType.VIDEO}),
}
"""What a collection of each kind may list."""


class CollectionMetadata(PhotreeModel):
    """Per-collection metadata stored in ``.photree/collection.yaml``."""

    id: CollectionId = Field(description="UUID v7 identifying the collection.")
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

    def members(self) -> Mapping[MemberType, Sequence[MemberId]]:
        """Return the member lists by the type of member each holds."""
        return {
            MemberType.ALBUM: self.albums,
            MemberType.COLLECTION: self.collections,
            MemberType.IMAGE: self.images,
            MemberType.VIDEO: self.videos,
        }
